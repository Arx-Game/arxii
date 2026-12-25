"""Beat evaluation service for the stories system.

Public API:
    evaluate_auto_beats(progress) — re-evaluates all auto-detected beats in the
        progress's current episode, recording BeatCompletion rows for any that
        transition from UNSATISFIED to a resolved outcome.

    record_gm_marked_outcome(*, progress, beat, outcome, gm_notes,
        participants, extra_participants) — GM's manual call to mark a GM_MARKED
        beat with SUCCESS or FAILURE. ``participants`` is the explicit list of
        Persona instances for GROUP-owned LEGEND_AWARD pools; ``extra_participants``
        extends the primary persona for CHARACTER-owned pools.

    record_aggregate_contribution(*, beat, character_sheet, points, source_note) —
        records a per-character contribution toward an AGGREGATE_THRESHOLD beat and
        re-evaluates the beat within the same atomic transaction.

    record_outcome_tier_completion(*, progress, beat, outcome_tier, participants,
        gm_notes) — machine-graded completion for an OUTCOME_TIER beat from a known
        CheckOutcome (combat/battle/decisive-check auto-wire; a scenario run
        reports through record_scenario_outcome instead); fires only the pool's
        consequences matching that tier.

    record_scenario_outcome(*, progress, beat, outcome, outcome_tier, outcome_key,
        participants) - completion for an OUTCOME_TIER beat whose run played out
        on a mission scenario graph (#3560, #3565): the graph already decided
        SUCCESS/FAILURE and which MissionOption ended the run, so this records
        both rather than re-deriving them from a tier.

    beat_for_scene_conclusion(scene, explicit_beat) - the one beat a concluded
        fight or battle may grade (#3559): an explicit routed beat wins,
        otherwise the scene's running beat when the GM declared the fight
        itself as the objective (kind ENCOUNTER), else None.

    expire_overdue_beats(now) - completes every UNSATISFIED beat with a past
        deadline via expire_beat (#3558), one savepoint per beat. Returns the
        count of beats whose outcome changed. Idempotent; safe for a cron hook.

    complete_beat_expired(beat) - resolves a beat EXPIRED as a real completion
        (#3558): fires the authored expired pool (LEGEND_AWARD skipped), grades
        open stakes LOSS, closes the contract, and writes the ledger row.

    expire_beat(beat, now=None) - locks the beat, checks the deadline, and
        delegates to complete_beat_expired. Idempotent; the cron sweep's and
        lazy-expiry sites' per-beat entry point.
"""

from __future__ import annotations

import functools
import logging
from typing import TYPE_CHECKING, cast

from django.db import transaction
from django.db.models import Q

from world.character_sheets.models import CharacterSheet
from world.items.services.trophies import link_trophy
from world.roster.models import RosterEntry
from world.scenes.name_search import worn_persona_of_sheet
from world.societies.constants import RenownRisk
from world.stories.constants import (
    BeatKind,
    BeatOutcome,
    BeatPredicateType,
    ProgressStatus,
    StoryMilestoneType,
    StoryOwner,
)
from world.stories.models import AggregateBeatContribution, Beat, BeatCompletion, Era, StoryProgress
from world.stories.types import AnyStoryProgress, StoryStatus

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from datetime import datetime

    from evennia.objects.models import ObjectDB

    from actions.models.consequence_pools import ConsequencePool
    from world.checks.types import ResolutionContext
    from world.combat.models import CombatEncounter
    from world.gm.models import GMProfile
    from world.items.models import ItemInstance
    from world.scenes.models import Persona, Scene as SceneModel
    from world.societies.models import LegendEntry, LegendSourceType
    from world.stories.models import Episode, StakeContractActivation, Story
    from world.traits.models import CheckOutcome


def evaluate_auto_beats(progress: AnyStoryProgress) -> None:
    """Re-evaluate all auto-detectable beats in the progress's current episode.

    For each beat whose predicate_type is not GM_MARKED:
        - Evaluate the predicate against the progress's character (CHARACTER owner)
          or skip character-specific checks (GROUP / GLOBAL owner, where auto-beats
          must be non-character predicates such as STORY_AT_MILESTONE).
        - If the beat is currently UNSATISFIED and the predicate now yields a
          resolved outcome (SUCCESS / FAILURE / EXPIRED), flip the outcome
          in-place and write a BeatCompletion row.

    GM_MARKED beats are left completely untouched — they require an explicit
    ``record_gm_marked_outcome`` call.

    Does nothing and returns cleanly when ``progress.current_episode`` is None.

    After beat evaluation, idempotently opens a SessionRequest when the episode
    is now ready-to-run and requires GM involvement.
    """
    if progress.current_episode is None:
        return

    owner = progress.story.owner
    era = Era.objects.get_active()

    # CHARACTER owner: we need the character sheet for predicate evaluation.
    sheet: CharacterSheet | None = None
    roster_entry = None
    if owner == StoryOwner.CHARACTER:
        sheet = progress.character_sheet
        roster_entry = _current_roster_entry(sheet)

    beats = Beat.objects.filter(episode=progress.current_episode)
    with transaction.atomic():
        for beat in beats:
            _evaluate_and_record_beat(beat, progress, owner, sheet, roster_entry, era)

        # Write-path hook: open a SessionRequest if the episode is now ready-to-run
        # and requires a GM session. Idempotent — safe to call unconditionally.
        from world.stories.services.scheduling import maybe_create_session_request  # noqa: PLC0415

        maybe_create_session_request(progress)


_GM_MARKED_VALID_OUTCOMES = {BeatOutcome.SUCCESS, BeatOutcome.FAILURE}


def record_gm_marked_outcome(  # noqa: PLR0913
    *,
    progress: AnyStoryProgress,
    beat: Beat,
    outcome: BeatOutcome,
    gm_notes: str = "",
    participants: list[Persona] | None = None,
    extra_participants: list[Persona] | None = None,
    resolved_by: GMProfile | None = None,
    outcome_key: str = "",
    danger_declared_after: str = RenownRisk.NONE,
    from_run: bool = False,
) -> BeatCompletion:
    """Record a GM's manual outcome on a GM_MARKED beat.

    Works across all three owners:
      - CHARACTER: writes character_sheet (from StoryProgress).
      - GROUP:     writes gm_table (from GroupStoryProgress).
      - GLOBAL:    writes neither (the beat's story owner is the sole identifier).

    ``participants`` — the Persona instances credited for a GROUP-owned beat. With
        nobody named, a completion that awards legend and holds no stakes contract
        credits the members with a seat at the run's table, and on a covenant's story
        only those in the covenant (``_seated_members``).

    ``extra_participants`` — additional Persona instances to credit alongside
        the progress's primary persona in CHARACTER owner. Ignored for other
        owners.

    ``resolved_by`` — the GM (Lead GM or an approved Assistant GM — whoever
        actually called this) credited with GM Story Reward XP (#2123) when
        the outcome resolves SUCCESS/FAILURE. ``None`` skips the award (no
        GM identity resolved by the caller, or a machine-graded completion
        via ``record_outcome_tier_completion``, which never passes this).

    ``outcome_key`` - the MissionOption.key that ended a mission-scenario run,
        when this GM_MARKED beat completed via the mission→beat seam (#3560).
        Blank for an actual GM manual call.

    ``danger_declared_after`` - danger the GM adds when marking the beat, beyond the risk set
        beforehand (#4599, rule 31). The serializer already capped it by the GM's level cap;
        settlement takes the higher of it and the contract's locked risk.

    Defensive assertions (programmer errors — the API serializer validates these
    for user-facing calls; assertions guard direct service callers):
        - beat.predicate_type == GM_MARKED
        - outcome in {SUCCESS, FAILURE}

    ``from_run`` - True when a mission run reports the ending, not a GM. A run has to end,
        so legend nobody can be credited with is left out and logged (#5849).

    Raises ``LegendAwardScopeError`` or ``LegendAwardParticipantMissingError`` before
    anything is written when a GM's mark has legend nobody could be credited with.

    Flips beat.outcome in-place, creates and returns a BeatCompletion row.
    """
    # Defensive guard: MarkBeatInputSerializer validates this for API callers.
    if beat.predicate_type != BeatPredicateType.GM_MARKED:
        msg = (
            f"Beat {beat.pk} is not GM_MARKED (type={beat.predicate_type}); "
            "only GM_MARKED beats can be resolved via record_gm_marked_outcome."
        )
        raise ValueError(msg)
    # Defensive guard: ChoiceField in MarkBeatInputSerializer validates this.
    if outcome not in _GM_MARKED_VALID_OUTCOMES:
        msg = (
            f"Outcome {outcome!r} is not valid for a GM-marked resolution; "
            f"must be one of {_GM_MARKED_VALID_OUTCOMES}."
        )
        raise ValueError(msg)

    owner = progress.story.owner
    explicit_participants = _marked_participants(
        progress,
        beat,
        outcome,
        participants=participants,
        extra_participants=extra_participants,
        outcome_key=outcome_key,
    )
    if not from_run:
        _check_legend_can_be_credited(beat, outcome, progress, explicit_participants, outcome_key)
    completion_kwargs = _owner_completion_kwargs(
        beat=beat,
        outcome=outcome,
        era=Era.objects.get_active(),
        gm_notes=gm_notes,
        progress=progress,
        owner=owner,
        outcome_key=outcome_key,
    )
    completion_kwargs["danger_declared_after"] = danger_declared_after
    return _create_completion_and_fire_pool(
        beat=beat,
        outcome=outcome,
        completion_kwargs=completion_kwargs,
        progress=progress,
        owner=owner,
        explicit_participants=explicit_participants,
        resolved_by=resolved_by,
        outcome_key=outcome_key,
    )


def _legend_pool(beat: Beat, outcome: BeatOutcome, outcome_key: str) -> ConsequencePool | None:
    """A pool with a LEGEND_AWARD that this completion would fire, or None.

    Both places one can fire from: the beat's own pool and the branch each open stake takes.
    """
    from world.stories.services.stake_resolution import (  # noqa: PLC0415
        _open_stakes_for,
        _select_stake_resolution,
        _withdrawn_consent_stake_ids,
    )

    pools = [_pool_for_outcome(beat, outcome)]
    stakes = _open_stakes_for(beat)
    if stakes:
        withdrawn = _withdrawn_consent_stake_ids(beat, stakes)
        for stake in stakes:
            resolution, _column = _select_stake_resolution(
                stake, outcome, withdrawn, outcome_key=outcome_key
            )
            if resolution is not None:
                pools.append(resolution.consequence_pool)
    return next((pool for pool in pools if pool and _pool_has_legend_award(pool)), None)


def _marked_participants(  # noqa: PLR0913 - keyword-only past the run and its beat
    progress: AnyStoryProgress,
    beat: Beat,
    outcome: BeatOutcome,
    *,
    participants: list[Persona] | None = None,
    extra_participants: list[Persona] | None = None,
    fought: list[Persona] | None = None,
    outcome_key: str = "",
) -> list[Persona] | None:
    """Who a completion names: for a GROUP story's legend with nobody named, its members.

    A covenant's story counts only the seated members who are in the covenant.

    ``fought`` is the faces of those who fought the fight that ends the beat, None when no
    fight ends it; when the completion awards legend and nobody is named, they are credited
    and no member is, even when the list is empty.

    A completion that awards no legend keeps what was named, so its stakes and effects
    reach nobody new. So does a beat under a stakes contract: the contract has its own list
    of who took part.
    """
    from world.stories.services.stakes import get_open_activation  # noqa: PLC0415

    owner = progress.story.owner
    if owner != StoryOwner.GROUP:
        return extra_participants
    if participants or get_open_activation(beat) is not None:
        return participants
    if _legend_pool(beat, outcome, outcome_key) is None:
        return participants
    return _seated_members(progress, owner) if fought is None else fought


def _seated_members(progress: AnyStoryProgress, owner: str) -> list[Persona]:
    """The faces seated at the run's table that may earn the story's legend.

    A seat is not enough on a covenant's story: the table may seat people for other
    stories, and leaving the covenant does not end a seat.
    """
    members = _expiry_participants(progress, owner)
    covenant = progress.story.covenant
    if covenant is None:
        return members
    sworn = {m.character_sheet_id for m in covenant.member_roster.active_memberships}
    return [face for face in members if face.character_sheet_id in sworn]


def _legend_goes_to_nobody(
    completion: BeatCompletion,
    progress: AnyStoryProgress | None,
    owner: str,
    explicit_participants: list[Persona] | None,
) -> bool:
    """True, and logged, when a completion awards legend and nobody can be credited with it.

    What ends a beat in play (a fight, battle, check, mission run, contribution or deadline)
    has to end, so the beat completes without the legend (#5849). A GM's mark is refused
    before it gets here.
    """
    beat = completion.beat
    if _resolve_participants_for_pool(
        completion=completion,
        progress=progress,
        owner=owner,
        explicit_participants=explicit_participants,
    ):
        return False
    if _legend_pool(beat, completion.outcome, completion.outcome_key) is None:
        return False
    logger.warning("Beat %s completes without its legend: nobody can be credited.", beat.pk)
    return True


def _check_legend_can_be_credited(
    beat: Beat,
    outcome: BeatOutcome,
    progress: AnyStoryProgress,
    explicit_participants: list[Persona] | None,
    outcome_key: str = "",
) -> None:
    """Refuse, before anything is written, a completion whose legend nobody could get.

    The pool guard (``_check_legend_award_guards``) would refuse it too, but only after the
    beat was flipped, and the rollback leaves the cached ``Beat`` reading as marked.
    A beat under a stakes contract pays its legend through the contract, so it passes.
    """
    from world.stories.services.stakes import get_open_activation  # noqa: PLC0415

    if get_open_activation(beat) is not None:
        return
    pool = _legend_pool(beat, outcome, outcome_key)
    if pool is None:
        return
    owner = progress.story.owner
    if owner == StoryOwner.CHARACTER:
        participants = _character_owner_participants(progress, explicit_participants)
    elif owner == StoryOwner.GROUP:
        participants = explicit_participants or []
    else:
        participants = []
    _check_legend_award_guards(
        pool=pool, owner=owner, participants=participants, skipping_legend=False
    )


def legend_mark_refusal(
    *,
    progress: AnyStoryProgress,
    beat: Beat,
    outcome: BeatOutcome,
    participants: list[Persona] | None,
    extra_participants: list[Persona] | None,
) -> str | None:
    """Why marking this beat would be refused for its legend, or None.

    The web's input serializer asks it, so the GM gets the sentence as a refused request.
    """
    from world.societies.exceptions import LegendError  # noqa: PLC0415

    explicit = _marked_participants(
        progress,
        beat,
        outcome,
        participants=participants,
        extra_participants=extra_participants,
    )
    try:
        _check_legend_can_be_credited(beat, outcome, progress, explicit)
    except LegendError as exc:
        return exc.user_message
    return None


def _owner_completion_kwargs(  # noqa: PLR0913
    *,
    beat: Beat,
    outcome: BeatOutcome,
    era: Era | None,
    gm_notes: str,
    progress: AnyStoryProgress,
    owner: str,
    outcome_tier: CheckOutcome | None = None,
    outcome_key: str = "",
) -> dict:
    """Build BeatCompletion.objects.create() kwargs for the given story owner.

    Shared by record_gm_marked_outcome, record_outcome_tier_completion and
    record_scenario_outcome - all write the same owner-aware FK shape
    (character_sheet+roster_entry for CHARACTER, gm_table for GROUP, neither
    for GLOBAL); the machine-driven paths also carry outcome_tier/outcome_key.
    """
    kwargs: dict = {
        "beat": beat,
        "outcome": outcome,
        "era": era,
        "gm_notes": gm_notes,
        "outcome_key": outcome_key,
    }
    if outcome_tier is not None:
        kwargs["outcome_tier"] = outcome_tier
    if owner == StoryOwner.CHARACTER:
        sheet: CharacterSheet = progress.character_sheet
        kwargs["character_sheet"] = sheet
        kwargs["roster_entry"] = _current_roster_entry(sheet)
    elif owner == StoryOwner.GROUP:
        kwargs["gm_table"] = progress.gm_table
        # Audit: which table's session actually resolved this beat. Defaults to
        # the story's own table today; a crossover resolution path may override
        # this with the resolving table (#2002). Read-only; no behavior change.
        kwargs["ran_by_table"] = progress.gm_table
    # GLOBAL: no owner-specific FK
    return kwargs


def _settlement_scene(beat: Beat) -> SceneModel | None:
    """Return the active scene running or linked to ``beat`` for witness context."""
    from world.scenes.models import Scene  # noqa: PLC0415
    from world.stories.models import EpisodeScene  # noqa: PLC0415

    scene = Scene.objects.filter(running_beat=beat, is_active=True).first()
    if scene is not None:
        return scene
    link = (
        EpisodeScene.objects.filter(episode=beat.episode, scene__is_active=True)
        .select_related("scene")
        .order_by("order")
        .first()
    )
    return link.scene if link is not None else None


def _settlement_sheets(
    *,
    activation: StakeContractActivation,
    completion: BeatCompletion,
    progress: AnyStoryProgress | None,
    owner: str,
    explicit_participants: list[Persona] | None,
) -> list[CharacterSheet]:
    """Resolve every participant sheet with provenance for an activation.

    Explicit completion participants are authoritative for combat and GM runs.
    The contribution ledger and active scene participants fill in actors who did
    not make a check, so a quiet participant still receives their shared deed.
    """
    personas = _resolve_participants_for_pool(
        completion=completion,
        progress=progress,
        owner=owner,
        explicit_participants=explicit_participants,
    )
    sheets: dict[int, CharacterSheet] = {
        sheet.pk: sheet for sheet in activation.participant_sheets.all()
    }
    for persona in personas:
        sheets[persona.character_sheet_id] = persona.character_sheet
    for sheet in CharacterSheet.objects.filter(
        legend_contributions__activation=activation
    ).distinct():
        sheets[sheet.pk] = sheet
    scene = _settlement_scene(completion.beat)
    if scene is not None:
        from world.roster.models import RosterEntry  # noqa: PLC0415

        room = scene.room
        location_ids = {obj.pk for obj in room.contents} if room is not None else set()
        for participation in scene.participations.filter(
            is_gm=False, left_at__isnull=True
        ).select_related("account"):
            for entry in RosterEntry.objects.for_account(participation.account):
                sheet = entry.character_sheet
                if sheet.character_id in location_ids:
                    sheets[sheet.pk] = sheet
    return list(sheets.values())


def _authored_legend_context(
    pool: ConsequencePool | None, beat: Beat
) -> tuple[LegendSourceType, str]:
    """Return authored source/title text for settlement, if present.

    A deed is public, so one with no text of its own is called after the story. The beat's
    ``internal_description`` is the GM's (#5764).
    """
    from world.societies.models import LegendSourceType  # noqa: PLC0415

    beat_text = beat.player_resolution_text or beat.episode.chapter.story.title
    if pool is not None:
        from world.checks.consequence_resolution import resolve_pool_consequences  # noqa: PLC0415
        from world.checks.constants import EffectType  # noqa: PLC0415

        for consequence in resolve_pool_consequences(pool):
            effect = (
                consequence.effects.filter(effect_type=EffectType.LEGEND_AWARD)
                .select_related("legend_source_type")
                .first()
            )
            if effect is not None:
                return effect.legend_source_type, effect.legend_description_template or beat_text

    source, _ = LegendSourceType.objects.get_or_create(
        name="Story",
        defaults={"description": "Legend earned by completing a story beat."},
    )
    return source, beat_text


def _settle_completion_legend(  # noqa: PLR0913
    *,
    activation: StakeContractActivation | None,
    completion: BeatCompletion,
    progress: AnyStoryProgress | None,
    owner: str,
    explicit_participants: list[Persona] | None,
    pool: ConsequencePool | None,
) -> list[LegendEntry]:
    """Settle one ordinary story completion through the authoritative seam.

    Returns the Legend deeds it minted (#4530), so the items the completion's stake rewards
    granted can be linked to them as trophies. A beat with no contract pays nothing unless
    its GM declared danger afterwards (#4599, rule 31), which pays at Personal scope.
    """
    from world.stories.services.legend_settlement import (  # noqa: PLC0415
        settle_declared_danger,
        settle_legend_for_activation,
    )

    declared_after = completion.danger_declared_after
    if activation is None and declared_after == RenownRisk.NONE:
        return []

    source_type, description = _authored_legend_context(pool, completion.beat)
    scene = _settlement_scene(completion.beat)
    if activation is None:
        sheets = _declared_danger_sheets(
            completion=completion,
            progress=progress,
            owner=owner,
            explicit_participants=explicit_participants,
        )
        report = settle_declared_danger(
            beat=completion.beat,
            sheets=sheets,
            declared_after=declared_after,
            source_type=source_type,
            title=description,
            description=description,
            scene=scene,
        )
    else:
        sheets = _settlement_sheets(
            activation=activation,
            completion=completion,
            progress=progress,
            owner=owner,
            explicit_participants=explicit_participants,
        )
        report = settle_legend_for_activation(
            activation,
            sheets=sheets,
            source_type=source_type,
            title=description,
            description=description,
            scene=scene,
            declared_after=declared_after,
        )
    if not report.minted:
        logger.info("Beat %s settled no Legend: %s", completion.beat_id, report.reason)
    return list(report.entries)


def _declared_danger_sheets(
    *,
    completion: BeatCompletion,
    progress: AnyStoryProgress | None,
    owner: str,
    explicit_participants: list[Persona] | None,
) -> list[CharacterSheet]:
    """The sheets a no-contract beat's declared danger pays: the beat's resolved participants."""
    personas = _resolve_participants_for_pool(
        completion=completion,
        progress=progress,
        owner=owner,
        explicit_participants=explicit_participants,
    )
    return list({p.character_sheet_id: p.character_sheet for p in personas}.values())


def _story_end_sheets(completions: list[BeatCompletion]) -> list[CharacterSheet]:
    """Everyone who took part in any contract this table's run settled."""
    activation_ids = [c.stake_activation_id for c in completions if c.stake_activation_id]
    return list(
        CharacterSheet.objects.filter(
            Q(stake_contract_activations__in=activation_ids)
            | Q(legend_contributions__activation__in=activation_ids)
        ).distinct()
    )


def _run_completions(story_id: int, progress: AnyStoryProgress, owner: str) -> list[BeatCompletion]:
    """This table's staked completions of the story's beats: the beats a story end adds up."""
    completions = BeatCompletion.objects.filter(
        beat__episode__chapter__story_id=story_id,
        stake_activation__isnull=False,
    ).select_related("stake_activation__beat__episode__chapter__story")
    if owner == StoryOwner.CHARACTER:
        completions = completions.filter(character_sheet=progress.character_sheet)
    elif owner == StoryOwner.GROUP:
        completions = completions.filter(gm_table=progress.gm_table)
    return list(completions)


def _settle_story_end_if_final(
    *, beat: Beat, outcome: BeatOutcome, progress: AnyStoryProgress, owner: str
) -> None:
    """Pay a table's bulk Legend at its final beat, once (#4599, rules 18 to 21).

    The final beat is the completion that leaves no beat unresolved in an ending episode
    (``Episode.is_ending``). At that moment the run is set Completed and the story end
    settles for the table. Expiry is a routing loss, not a finished story, and never ends one.
    """
    from world.stories.services.frontier import set_progress_status  # noqa: PLC0415

    episode = beat.episode
    if outcome == BeatOutcome.EXPIRED or not episode.is_ending:
        return
    if progress.status == ProgressStatus.COMPLETED:
        return
    if episode.beats.filter(outcome=BeatOutcome.UNSATISFIED).exists():
        return
    set_progress_status(progress, ProgressStatus.COMPLETED)
    settle_story_end_for_run(
        story=episode.chapter.story, progress=progress, owner=owner, scene=_settlement_scene(beat)
    )


def settle_story_end_for_run(
    *, story: Story, progress: AnyStoryProgress, owner: str, scene: SceneModel | None = None
) -> None:
    """Pay one table's bulk Legend for a story it has finished (#4599, rules 18 to 21).

    The one function every way a story ends goes through: the final beat of an ending
    episode and the explicit complete-story action. It adds up every staked beat the table
    completed in this run and settles the story end once for it.
    """
    from world.societies.models import LegendSourceType  # noqa: PLC0415
    from world.stories.services.legend_settlement import settle_story_end  # noqa: PLC0415

    completions = _run_completions(story.pk, progress, owner)
    if not completions:
        return
    source_type, _ = LegendSourceType.objects.get_or_create(
        name="Story",
        defaults={"description": "Legend earned by completing a story beat."},
    )
    report = settle_story_end(
        story=story,
        completions=completions,
        sheets=_story_end_sheets(completions),
        source_type=source_type,
        scene=scene,
    )
    if not report.minted:
        logger.info("Story %s settled no story-end Legend: %s", story.pk, report.reason)


def _credit_completion_gm_reward(
    *,
    beat: Beat,
    outcome: BeatOutcome,
    progress: AnyStoryProgress,
    owner: str,
    resolved_by: GMProfile | None,
) -> None:
    """Credit a GM for a qualifying marked outcome after the completion commits."""
    if resolved_by is None or outcome not in _GM_MARKED_VALID_OUTCOMES:
        return
    from world.gm.models import GMRewardConfig  # noqa: PLC0415
    from world.stories.services.gm_rewards import credit_gm_story_reward  # noqa: PLC0415

    reward_character_sheet = progress.character_sheet if owner == StoryOwner.CHARACTER else None
    reward_gm_table = progress.gm_table if owner == StoryOwner.GROUP else None
    config = GMRewardConfig.load()
    credit_gm_story_reward(
        resolved_by=resolved_by,
        owner=owner,
        character_sheet=reward_character_sheet,
        gm_table=reward_gm_table,
        per_player_xp=config.beat_xp_per_player,
        event_cap=config.beat_xp_cap,
        label=f"beat #{beat.pk} resolved",
    )


def _create_completion_and_fire_pool(  # noqa: PLR0913
    *,
    beat: Beat,
    outcome: BeatOutcome,
    completion_kwargs: dict,
    progress: AnyStoryProgress | None,
    owner: str,
    explicit_participants: list[Persona] | None,
    outcome_tier: CheckOutcome | None = None,
    outcome_key: str = "",
    resolved_by: GMProfile | None = None,
    skip_effect_types: frozenset[str] = frozenset(),
    defer_notify: bool = False,
    pays_legend: bool = True,
    encounter: CombatEncounter | None = None,
) -> BeatCompletion:
    """Persist the outcome, create the BeatCompletion, and fire its consequence pool.

    Shared atomic-transaction tail for record_gm_marked_outcome and
    record_outcome_tier_completion: flips beat.outcome in-place, creates the
    BeatCompletion row, fires the matching consequence pool (tier-aware when
    outcome_tier is set), resolves the beat's stakes (#1770 PR2 - per-stake
    machine grading), closes
    the open stake activation, and opens a SessionRequest if the episode is now
    ready-to-run. Notifies after the ``with transaction.atomic():`` block above
    exits so a notify failure can't roll back the completion.

    ``defer_notify`` - False (default) calls ``_notify_beat_completion``
    directly, exactly as before this flag existed. record_gm_marked_outcome and
    record_outcome_tier_completion are NOT themselves atomic, so their calls
    land after the real commit already; a global switch to
    ``transaction.on_commit`` would silently drop the notification in every
    existing narrative test, because Django's ``TestCase`` wraps each test in a
    transaction it rolls back rather than commits, and on_commit callbacks
    never run without an explicit commit or
    ``captureOnCommitCallbacks(execute=True)``. Pass ``defer_notify=True`` only
    from a caller that itself wraps this whole tail in a further
    ``@transaction.atomic`` (currently just complete_beat_expired via
    expire_beat/expire_overdue_beats, #3558): there, the block below is merely
    a savepoint, so a direct call would run inside the still-open outer
    transaction - a notify failure would roll back the whole completion, and
    the real-time push could reach a client before the commit. Deferring via
    ``transaction.on_commit`` schedules the notify for when the OUTER
    transaction actually commits.

    ``resolved_by`` (#2123) - only ever passed by record_gm_marked_outcome
    (never by the machine-graded record_outcome_tier_completion, which is
    OUTCOME_TIER-only and excluded from GM Story Reward by construction).
    Credits GM Story Reward XP after commit when the outcome is SUCCESS or
    FAILURE (EXPIRED is system-caused, not GM effort, and never reaches this
    path via record_gm_marked_outcome anyway - _GM_MARKED_VALID_OUTCOMES
    excludes it).

    ``pays_legend`` - False only for a battle's own conclusion, which pays the staked beat's
    Legend itself at fight size Battle (#4599): the beat share is not paid a second time.

    When nobody can be credited, every LEGEND_AWARD is left unfired, on the beat's pool and
    on its stakes' branches (#5849).

    ``encounter`` - the fight that ended the beat; it prices the beat pool's legend, as
    the fight is already marked complete by now.

    A withdrawal (combat FLED/ABANDONED) never reaches this function - it
    resolves through the separate resolve_stakes_for_withdrawal instead,
    leaving the beat's own outcome untouched (#3559).
    """
    from world.checks.constants import EffectType  # noqa: PLC0415
    from world.stories.services.scheduling import maybe_create_session_request  # noqa: PLC0415
    from world.stories.services.stake_resolution import (  # noqa: PLC0415
        resolve_stakes_for_completion,
    )
    from world.stories.services.stakes import get_open_activation  # noqa: PLC0415

    with transaction.atomic():
        # Lock the beat so a replay or racing completion returns the existing
        # ledger row before any consequence or Legend can fire twice.
        locked_beat = Beat.objects.select_for_update().get(pk=beat.pk)
        if locked_beat.outcome != BeatOutcome.UNSATISFIED:
            existing = BeatCompletion.objects.filter(beat=locked_beat).order_by("-pk").first()
            if existing is not None:
                return existing
        beat = locked_beat
        activation = get_open_activation(beat)
        settlement_pool = _pool_for_outcome(beat, outcome)
        beat.outcome = outcome
        beat.outcome_key = outcome_key
        beat.save(update_fields=["outcome", "outcome_key", "updated_at"])

        completion = BeatCompletion.objects.create(**completion_kwargs, stake_activation=activation)

        # A contract pays the legend itself.
        legend_skip = (
            frozenset({EffectType.LEGEND_AWARD})
            if activation is not None
            or _legend_goes_to_nobody(completion, progress, owner, explicit_participants)
            else frozenset()
        )
        _maybe_fire_pool_on_completion(
            completion=completion,
            progress=progress,
            owner=owner,
            explicit_participants=explicit_participants,
            outcome_tier=outcome_tier,
            skip_effect_types=skip_effect_types | legend_skip,
            encounter=encounter,
        )

        granted_items: list[ItemInstance] = []
        resolve_stakes_for_completion(
            beat=beat,
            outcome=outcome,
            completion=completion,
            progress=progress,
            owner=owner,
            explicit_participants=explicit_participants,
            outcome_tier=outcome_tier,
            outcome_key=completion.outcome_key,
            skip_effect_types=legend_skip,
            granted_items=granted_items,
        )

        # Expiry is a routing loss, not a completed perilous deed; retain the
        # existing no-Legend expiry rule even though it closes the activation.
        if outcome != BeatOutcome.EXPIRED and pays_legend:
            minted = _settle_completion_legend(
                activation=activation,
                completion=completion,
                progress=progress,
                owner=owner,
                explicit_participants=explicit_participants,
                pool=settlement_pool,
            )
            # #4530: an item a won stake granted is a trophy of the deed it was won on.
            for item in granted_items:
                link_trophy(item, minted)

        from world.stories.services.stakes import resolve_open_activation  # noqa: PLC0415

        resolve_open_activation(beat)

        from world.scenes.clock_services import close_open_clock_for_beat  # noqa: PLC0415
        from world.scenes.constants import SceneClockClosedReason  # noqa: PLC0415

        # #3567: a clock that filled is already closed FILLED; any other route closes it.
        close_open_clock_for_beat(beat, SceneClockClosedReason.COMPLETED)

        # Write-path hook: open a SessionRequest if the episode is now ready-to-run
        # and requires a GM session. Idempotent — safe to call unconditionally.
        if progress is not None:
            maybe_create_session_request(progress)
            _settle_story_end_if_final(beat=beat, outcome=outcome, progress=progress, owner=owner)

    if progress is not None:
        if defer_notify:
            transaction.on_commit(functools.partial(_notify_beat_completion, completion, progress))
        else:
            _notify_beat_completion(completion, progress)

    if progress is not None:
        _credit_completion_gm_reward(
            beat=beat, outcome=outcome, progress=progress, owner=owner, resolved_by=resolved_by
        )

    return completion


def _derive_outcome_tier_outcome(beat: Beat, outcome_tier: CheckOutcome) -> BeatOutcome:
    """Derive the coarse BeatOutcome for a graded CheckOutcome: the plain sign rule.

    success_level > 0 -> SUCCESS; success_level <= 0 -> FAILURE. A roll beyond
    every authored tier no longer defers to PENDING_GM_REVIEW (#3559) - the
    caller fires whatever the pool has at or below the rolled tier via
    ``clamp_tier_to_pool`` (see ``_fire_pool_with_context``); ``beat`` is
    unused now but kept for call-site stability.
    """
    del beat
    return BeatOutcome.SUCCESS if outcome_tier.success_level > 0 else BeatOutcome.FAILURE


def record_outcome_tier_completion(  # noqa: PLR0913 - keyword-only options
    *,
    progress: AnyStoryProgress,
    beat: Beat,
    outcome_tier: CheckOutcome,
    participants: list[Persona] | None = None,
    gm_notes: str = "",
    pays_legend: bool = True,
    fought: list[Persona] | None = None,
    encounter: CombatEncounter | None = None,
) -> BeatCompletion:
    """Record a machine-graded outcome on an OUTCOME_TIER beat.

    ``pays_legend`` is False when a battle's own conclusion pays the beat's Legend.
    ``fought`` and ``encounter`` come from a fight: who fought, and the fight that prices
    the legend. A completion that names nobody credits a covenant's members at the table.

    success_level > 0 is SUCCESS, otherwise FAILURE. The pool fires at the
    best authored tier not exceeding the roll (clamp_tier_to_pool, #3559); the
    completion records the true tier. A fled or abandoned fight never comes
    here: it resolves the stakes through resolve_stakes_for_withdrawal and
    leaves the beat open.
    """
    if beat.predicate_type != BeatPredicateType.OUTCOME_TIER:
        msg = (
            f"Beat {beat.pk} is not OUTCOME_TIER (type={beat.predicate_type}); "
            "only OUTCOME_TIER beats can be resolved via record_outcome_tier_completion."
        )
        raise ValueError(msg)

    owner = progress.story.owner
    outcome = _derive_outcome_tier_outcome(beat, outcome_tier)

    completion_kwargs = _owner_completion_kwargs(
        beat=beat,
        outcome=outcome,
        era=Era.objects.get_active(),
        gm_notes=gm_notes,
        progress=progress,
        owner=owner,
        outcome_tier=outcome_tier,
    )
    credited = _marked_participants(
        progress, beat, outcome, participants=participants, fought=fought
    )
    return _create_completion_and_fire_pool(
        beat=beat,
        outcome=outcome,
        completion_kwargs=completion_kwargs,
        progress=progress,
        owner=owner,
        explicit_participants=credited,
        outcome_tier=outcome_tier,
        pays_legend=pays_legend,
        encounter=encounter,
    )


def record_scenario_outcome(  # noqa: PLR0913
    *,
    progress: AnyStoryProgress,
    beat: Beat,
    outcome: BeatOutcome,
    outcome_tier: CheckOutcome | None,
    outcome_key: str,
    participants: list[Persona] | None = None,
) -> BeatCompletion:
    """Record a scenario run's ending on an OUTCOME_TIER beat (#3565, closes #3560).

    The scenario graph already decided the outcome: the terminal route's
    authored ``beat_outcome``, or the tier's sign when it left that blank, or
    SUCCESS for a tier-less terminal (see missions.services.beat). ``outcome_tier``
    is the graded tier when the terminal was a CHECK or ENCOUNTER route, so the
    tier-aware pool fires; a BRANCH terminal passes None and fires the coarse
    pool. ``outcome_key`` is the MissionOption.key that ended the run, which
    TransitionRequiredOutcome.required_outcome_key routes on.
    """
    if beat.predicate_type != BeatPredicateType.OUTCOME_TIER:
        msg = (
            f"Beat {beat.pk} is not OUTCOME_TIER (type={beat.predicate_type}); "
            "a scenario run can only resolve an OUTCOME_TIER beat here."
        )
        raise ValueError(msg)
    if outcome not in _GM_MARKED_VALID_OUTCOMES:
        msg = f"Outcome {outcome!r} is not a scenario ending; must be SUCCESS or FAILURE."
        raise ValueError(msg)
    owner = progress.story.owner
    completion_kwargs = _owner_completion_kwargs(
        beat=beat,
        outcome=outcome,
        era=Era.objects.get_active(),
        gm_notes="",
        progress=progress,
        owner=owner,
        outcome_tier=outcome_tier,
        outcome_key=outcome_key,
    )
    credited = _marked_participants(
        progress, beat, outcome, participants=participants, outcome_key=outcome_key
    )
    return _create_completion_and_fire_pool(
        beat=beat,
        outcome=outcome,
        completion_kwargs=completion_kwargs,
        progress=progress,
        owner=owner,
        explicit_participants=credited,
        outcome_tier=outcome_tier,
        outcome_key=outcome_key,
    )


def beat_for_scene_conclusion(scene: SceneModel | None, explicit_beat: Beat | None) -> Beat | None:
    """The one beat a concluded fight or battle may grade (#3559, objective-first).

    An explicitly linked beat wins; otherwise the scene's running beat, and only
    when the GM declared the fight itself as the objective (kind ENCOUNTER).
    Anything else grades nothing: a brawl during a heist never closes the heist.
    """

    def _gradable(beat: Beat | None) -> bool:
        return (
            beat is not None
            and beat.predicate_type == BeatPredicateType.OUTCOME_TIER
            and beat.outcome == BeatOutcome.UNSATISFIED
        )

    if _gradable(explicit_beat):
        return explicit_beat
    running = scene.running_beat if scene is not None else None
    if _gradable(running) and running.kind == BeatKind.ENCOUNTER:
        return running
    return None


def record_aggregate_contribution(
    *,
    beat: Beat,
    character_sheet: CharacterSheet,
    points: int,
    source_note: str = "",
) -> AggregateBeatContribution:
    """Record a character's contribution toward an AGGREGATE_THRESHOLD beat.

    After recording, re-evaluates the beat and flips its outcome to SUCCESS
    if the threshold is met, creating a BeatCompletion row atomically.

    Idempotent with respect to completions: if the beat is already SUCCESS,
    the contribution row is still recorded but no additional BeatCompletion
    is created.

    Raises:
        BeatNotResolvableError: if beat.predicate_type is not AGGREGATE_THRESHOLD,
            or if points <= 0.
    """
    # Defensive guards: ContributeBeatInputSerializer validates these for API callers.
    if beat.predicate_type != BeatPredicateType.AGGREGATE_THRESHOLD:
        msg = "Only AGGREGATE_THRESHOLD beats accept contributions."
        raise ValueError(msg)
    if points <= 0:
        msg = "Contribution points must be positive."
        raise ValueError(msg)

    era = Era.objects.get_active()
    roster_entry = _current_roster_entry(character_sheet)

    story = beat.episode.chapter.story
    owner = story.owner

    with transaction.atomic():
        contrib = AggregateBeatContribution.objects.create(
            beat=beat,
            character_sheet=character_sheet,
            persona=worn_persona_of_sheet(character_sheet),
            roster_entry=roster_entry,
            era=era,
            points=points,
            source_note=source_note,
        )
        # Re-evaluate only when the beat hasn't already crossed the threshold.
        if beat.outcome != BeatOutcome.SUCCESS:
            new_outcome = _evaluate_aggregate_beat(beat)
            if new_outcome == BeatOutcome.SUCCESS:
                _finalize_aggregate_crossing(
                    beat=beat,
                    story=story,
                    owner=owner,
                    character_sheet=character_sheet,
                    roster_entry=roster_entry,
                    era=era,
                )

        # Write-path hook: open a SessionRequest if the episode is now ready-to-run
        # and requires a GM session. Walk beat -> episode -> chapter -> story to
        # find the active progress record, then check eligibility.
        from world.stories.services.progress import get_active_progress_for_story  # noqa: PLC0415
        from world.stories.services.scheduling import maybe_create_session_request  # noqa: PLC0415

        progress = get_active_progress_for_story(story)
        if progress is not None:
            maybe_create_session_request(progress)

    return contrib


def _finalize_aggregate_crossing(  # noqa: PLR0913
    *,
    beat: Beat,
    story: Story,
    owner: str,
    character_sheet: CharacterSheet,
    roster_entry: RosterEntry | None,
    era: Era | None,
) -> None:
    """Flip an aggregate beat to SUCCESS and fire its completion side effects.

    Called by record_aggregate_contribution only after the contribution ledger
    has crossed the beat's required_points threshold. Must run inside the
    caller's atomic transaction. Persists the outcome, writes a owner-aware
    BeatCompletion, fires the consequence pool, and fans out the narrative
    notification.

    BeatCompletion attribution is owner-aware:
      - CHARACTER: attribute to the character who crossed it.
      - GROUP: attribute to the group (gm_table); individual contributions are
        already in the AggregateBeatContribution ledger.
      - GLOBAL: no FK required.
    """
    from world.stories.services.progress import (  # noqa: PLC0415
        get_active_progress_for_story,
    )

    completion_kwargs: dict = {
        "beat": beat,
        "outcome": BeatOutcome.SUCCESS,
        "era": era,
    }
    if owner == StoryOwner.CHARACTER:
        completion_kwargs["character_sheet"] = character_sheet
        completion_kwargs["roster_entry"] = roster_entry
    progress = get_active_progress_for_story(story)
    if owner == StoryOwner.GROUP and progress is not None:
        completion_kwargs["gm_table"] = progress.gm_table
        completion_kwargs["ran_by_table"] = progress.gm_table
    # GLOBAL: no owner-specific FK

    # The shared completion tail settles it like any marked beat: the pool fires (its
    # participants derived from the contribution ledger), the stakes grade at the WIN
    # column, the beat share and the story end pay, and the lock closes (#4599).
    _create_completion_and_fire_pool(
        beat=beat,
        outcome=BeatOutcome.SUCCESS,
        completion_kwargs=completion_kwargs,
        progress=progress,
        owner=owner,
        explicit_participants=None,
    )


def _expire_each(beats: list[Beat], *, now: datetime) -> int:
    """Expire every beat in ``beats`` in its own savepoint; count outcomes that changed.

    Log-and-continue (ADR-0256): one beat's failure never aborts the
    sweep or the request that triggered a lazy expiry.
    """
    count = 0
    for beat in beats:
        try:
            with transaction.atomic():
                before = beat.outcome
                expire_beat(beat, now=now)
                beat.refresh_from_db(fields=["outcome"])
                if beat.outcome != before:
                    count += 1
        except Exception:
            logger.exception("Expiring beat %s failed; continuing the sweep.", beat.pk)
    return count


def expire_overdue_beats(now: datetime | None = None) -> int:
    """Complete every UNSATISFIED beat whose deadline has passed as EXPIRED (#3558).

    Returns the count of beats whose outcome changed. Idempotent and safe for
    a cron hook; each beat runs in its own savepoint.
    """
    from django.utils import timezone  # noqa: PLC0415

    if now is None:
        now = timezone.now()
    overdue = Beat.objects.filter(
        outcome=BeatOutcome.UNSATISFIED, deadline__isnull=False, deadline__lt=now
    )
    return _expire_each(list(overdue), now=now)


_EXPIRY_NOTE = "Deadline passed."


@transaction.atomic
def complete_beat_expired(beat: Beat) -> BeatCompletion | None:
    """Resolve ``beat`` EXPIRED as a real completion (#3558).

    Fires the authored expired pool (every row, LEGEND_AWARD skipped: expiry
    earns no legend), grades open stakes LOSS, closes the contract, writes the
    ledger row and notifies once this function's own ``@transaction.atomic``
    actually commits (``defer_notify=True`` — this is the only caller of
    ``_create_completion_and_fire_pool`` that wraps the tail in its own
    transaction, so a direct notify would run inside a savepoint instead of
    after the real commit). A story with no active progress cannot be
    completed for anyone: the outcome still flips so routing sees it, and
    ``None`` is returned. No deadline check here; ``expire_beat`` guards the
    deadline and the scene clock (#3567) calls this directly when it fills.
    """
    from world.checks.constants import EffectType  # noqa: PLC0415
    from world.stories.services.progress import (  # noqa: PLC0415
        get_active_progress_for_story,
    )

    story = beat.episode.chapter.story
    progress = get_active_progress_for_story(story)
    if progress is None:
        logger.debug("Beat %s expired with no active progress; flipping only.", beat.pk)
        beat.outcome = BeatOutcome.EXPIRED
        beat.save(update_fields=["outcome", "updated_at"])
        return None

    owner = story.owner
    completion_kwargs = _owner_completion_kwargs(
        beat=beat,
        outcome=BeatOutcome.EXPIRED,
        era=Era.objects.get_active(),
        gm_notes=_EXPIRY_NOTE,
        progress=progress,
        owner=owner,
        outcome_tier=None,
    )
    return _create_completion_and_fire_pool(
        beat=beat,
        outcome=BeatOutcome.EXPIRED,
        completion_kwargs=completion_kwargs,
        progress=progress,
        owner=owner,
        explicit_participants=_expiry_participants(progress, owner),
        outcome_tier=None,
        skip_effect_types=frozenset({EffectType.LEGEND_AWARD}),
        defer_notify=True,
    )


@transaction.atomic
def expire_beat(beat: Beat, *, now: datetime | None = None) -> BeatCompletion | None:
    """Lock, check the deadline, then complete the beat EXPIRED.

    Lock-then-check closes the race between the cron sweep and a lazy
    transition-time expiry. Idempotent: an already-resolved beat or an
    unexpired deadline returns ``None`` untouched.
    """
    from django.utils import timezone  # noqa: PLC0415

    if now is None:
        now = timezone.now()
    beat = Beat.objects.select_for_update().get(pk=beat.pk)
    if beat.outcome != BeatOutcome.UNSATISFIED or beat.deadline is None or beat.deadline >= now:
        return None
    return complete_beat_expired(beat)


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


def _notify_beat_completion(
    completion: BeatCompletion,
    progress: AnyStoryProgress,
) -> None:
    """Lazy-import bridge to stories.services.narrative.notify_beat_completion.

    Centralises the call site so tests can monkey-patch a single helper
    when they want to suppress narrative side effects.
    """
    from world.stories.services.narrative import notify_beat_completion  # noqa: PLC0415

    notify_beat_completion(completion, progress)


def _evaluate_and_record_beat(  # noqa: PLR0913
    beat: Beat,
    progress: AnyStoryProgress,
    owner: str,
    sheet: CharacterSheet | None,
    roster_entry: RosterEntry | None,
    era: Era | None,
) -> None:
    """Evaluate a single beat within evaluate_auto_beats and record a completion if resolved.

    Called once per beat in the episode. Skips GM_MARKED and already-resolved beats.
    Must be called inside an atomic transaction (evaluate_auto_beats owns the transaction).
    """
    # GM_MARKED beats are never auto-evaluated.
    if beat.predicate_type == BeatPredicateType.GM_MARKED:
        return

    # Only transition beats that are still UNSATISFIED.
    if beat.outcome != BeatOutcome.UNSATISFIED:
        return

    # Dispatch by owner:
    #   CHARACTER + character-state predicate → evaluate against the owner's sheet.
    #   GROUP/GLOBAL + character-state predicate → ANY-member semantics
    #       (iterate active members; SUCCESS on first match).
    #   Any owner + non-character predicate (STORY_AT_MILESTONE, GM_MARKED skipped above)
    #       → evaluate via the no-sheet path.
    if owner == StoryOwner.CHARACTER and sheet is not None:
        new_outcome = _evaluate_predicate(beat, cast(StoryProgress, progress))
    elif _requires_character_sheet(beat):
        new_outcome = _evaluate_predicate_any_member(beat, progress)
    else:
        new_outcome = _evaluate_predicate_no_sheet(beat)
    if new_outcome == BeatOutcome.UNSATISFIED:
        return

    completion_kwargs: dict = {"beat": beat, "outcome": new_outcome, "era": era}
    if owner == StoryOwner.CHARACTER and sheet is not None:
        completion_kwargs["character_sheet"] = sheet
        completion_kwargs["roster_entry"] = roster_entry
    elif owner == StoryOwner.GROUP:
        completion_kwargs["gm_table"] = progress.gm_table
        completion_kwargs["ran_by_table"] = progress.gm_table
    # GLOBAL: no owner-specific FK

    # A covenant's legend goes to the members at the table. A legend nobody can be given
    # (a world story's) leaves the beat open: the change that met it must still happen.
    from world.societies.exceptions import LegendError  # noqa: PLC0415

    participants = _marked_participants(progress, beat, new_outcome)
    try:
        _check_legend_can_be_credited(beat, new_outcome, progress, participants)
    except LegendError as exc:
        logger.warning("Beat %s left open: %s", beat.pk, exc.user_message)
        return

    # The shared completion tail flips the outcome and settles it like any marked beat:
    # stakes grade, the beat share and the story end pay, and the lock closes (#4599).
    _create_completion_and_fire_pool(
        beat=beat,
        outcome=new_outcome,
        completion_kwargs=completion_kwargs,
        progress=progress,
        owner=owner,
        explicit_participants=participants,
    )


# Predicate types that require a CharacterSheet to evaluate.
_CHARACTER_SHEET_PREDICATES = {
    BeatPredicateType.CHARACTER_LEVEL_AT_LEAST,
    BeatPredicateType.ACHIEVEMENT_HELD,
    BeatPredicateType.CONDITION_HELD,
    BeatPredicateType.CODEX_ENTRY_UNLOCKED,
    BeatPredicateType.FACTION_STANDING_AT_LEAST,
    BeatPredicateType.NPC_REGARD_AT_LEAST,
}


def _requires_character_sheet(beat: Beat) -> bool:
    """Return True when this beat's predicate type needs a CharacterSheet to evaluate."""
    return beat.predicate_type in _CHARACTER_SHEET_PREDICATES


def _evaluate_predicate_no_sheet(beat: Beat) -> BeatOutcome:
    """Evaluate predicates that do not require a CharacterSheet.

    Currently only STORY_AT_MILESTONE is supported here; all other types
    return UNSATISFIED (they require a character sheet and should be guarded
    by _requires_character_sheet before calling this).
    """
    match beat.predicate_type:
        case BeatPredicateType.STORY_AT_MILESTONE:
            return _evaluate_story_at_milestone(beat)
        case _:
            return BeatOutcome.UNSATISFIED


def _evaluate_predicate_any_member(beat: Beat, progress: AnyStoryProgress) -> BeatOutcome:
    """Evaluate character-state predicates for GROUP/GLOBAL owner stories.

    Semantics: "ANY active member satisfies the predicate" — iterate the
    owner's active members and short-circuit on first SUCCESS. Returns
    UNSATISFIED when no member matches.

    SUCCESS is sticky at the caller level — _evaluate_and_record_beat only
    reaches this function for beats still in UNSATISFIED state, so a
    member leaving the group after the beat flipped cannot un-flip it.

    Uses the per-sheet predicate helpers (_evaluate_achievement_held etc.)
    so the member-check logic stays consistent with CHARACTER owner.
    """
    evaluate = {
        BeatPredicateType.ACHIEVEMENT_HELD: _evaluate_achievement_held,
        BeatPredicateType.CONDITION_HELD: _evaluate_condition_held,
        BeatPredicateType.CODEX_ENTRY_UNLOCKED: _evaluate_codex_entry_unlocked,
        BeatPredicateType.CHARACTER_LEVEL_AT_LEAST: _evaluate_character_level,
        BeatPredicateType.FACTION_STANDING_AT_LEAST: _evaluate_faction_standing_at_least,
        BeatPredicateType.NPC_REGARD_AT_LEAST: _evaluate_npc_regard_at_least,
    }.get(beat.predicate_type)
    if evaluate is None:
        return BeatOutcome.UNSATISFIED
    for member_sheet in _members_for_beat(beat, progress):
        if evaluate(beat, member_sheet) == BeatOutcome.SUCCESS:
            return BeatOutcome.SUCCESS
    return BeatOutcome.UNSATISFIED


def _members_for_beat(
    beat: Beat,
    progress: AnyStoryProgress,
) -> Iterator[CharacterSheet]:
    """Yield active member CharacterSheets for the beat's story owner.

    GROUP owner: walk progress.gm_table.memberships filtering on
        left_at__isnull=True (active) → persona → character_sheet.
    GLOBAL owner: walk the story's participants (StoryParticipation with
        is_active=True) → character (ObjectDB) → sheet_data.
    CHARACTER owner: yield the single owning sheet (progress.character_sheet).
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

    story = beat.episode.chapter.story
    match story.owner:
        case StoryOwner.CHARACTER:
            if progress.character_sheet_id:
                yield progress.character_sheet
        case StoryOwner.GROUP:
            table = progress.gm_table
            memberships = table.memberships.filter(left_at__isnull=True).select_related(
                "persona__character_sheet",
            )
            for membership in memberships:
                persona = membership.persona
                if persona.character_sheet_id:
                    yield persona.character_sheet
        case StoryOwner.GLOBAL:
            participations = story.participants.filter(is_active=True).select_related(
                "character",
            )
            for participation in participations:
                try:
                    yield participation.character
                except CharacterSheet.DoesNotExist:
                    continue


def _evaluate_predicate(beat: Beat, progress: StoryProgress) -> BeatOutcome:
    """Dispatch on beat.predicate_type and return the current outcome.

    Returns UNSATISFIED when the predicate is not yet met or the type is
    unknown to this evaluator (e.g., GM_MARKED, future types).

    Note: AGGREGATE_THRESHOLD is intentionally excluded here. Aggregate beats
    are write-path-triggered: record_aggregate_contribution re-evaluates them
    directly when a contribution is recorded. They should not flip silently
    during evaluate_auto_beats, since no contribution event has fired.
    """
    sheet = progress.character_sheet

    match beat.predicate_type:
        case BeatPredicateType.CHARACTER_LEVEL_AT_LEAST:
            return _evaluate_character_level(beat, sheet)
        case BeatPredicateType.ACHIEVEMENT_HELD:
            return _evaluate_achievement_held(beat, sheet)
        case BeatPredicateType.CONDITION_HELD:
            return _evaluate_condition_held(beat, sheet)
        case BeatPredicateType.CODEX_ENTRY_UNLOCKED:
            return _evaluate_codex_entry_unlocked(beat, sheet)
        case BeatPredicateType.STORY_AT_MILESTONE:
            return _evaluate_story_at_milestone(beat)
        case BeatPredicateType.FACTION_STANDING_AT_LEAST:
            return _evaluate_faction_standing_at_least(beat, sheet)
        case BeatPredicateType.NPC_REGARD_AT_LEAST:
            return _evaluate_npc_regard_at_least(beat, sheet)
        case _:
            # GM_MARKED, AGGREGATE_THRESHOLD (write-path only), and future types.
            return BeatOutcome.UNSATISFIED


def _evaluate_character_level(beat: Beat, sheet: CharacterSheet) -> BeatOutcome:
    """Evaluate a CHARACTER_LEVEL_AT_LEAST predicate."""
    required = beat.required_level
    if required is None:
        # Misconfigured beat — treat as unsatisfied rather than crash.
        return BeatOutcome.UNSATISFIED
    if _character_level(sheet) >= required:
        return BeatOutcome.SUCCESS
    return BeatOutcome.UNSATISFIED


def _evaluate_faction_standing_at_least(beat: Beat, sheet: CharacterSheet) -> BeatOutcome:
    """Evaluate a FACTION_STANDING_AT_LEAST predicate (#1760).

    Reads the sheet's primary persona's reputation with the beat's required
    society or organization (exactly one is set, enforced by Beat.clean) and
    compares the raw stored value against required_standing. No standing row
    means reputation is implicitly 0 (so required_standing <= 0 passes).
    """
    from world.scenes.models import Persona  # noqa: PLC0415

    if beat.required_standing is None:
        return BeatOutcome.UNSATISFIED
    try:
        persona = sheet.primary_persona
    except Persona.DoesNotExist:
        return BeatOutcome.UNSATISFIED

    if beat.required_society_id is not None:
        from world.societies.models import SocietyReputation  # noqa: PLC0415

        row = SocietyReputation.objects.filter(
            persona=persona, society_id=beat.required_society_id
        ).first()
    elif beat.required_organization_id is not None:
        from world.societies.models import OrganizationReputation  # noqa: PLC0415

        row = OrganizationReputation.objects.filter(
            persona=persona, organization_id=beat.required_organization_id
        ).first()
    else:
        return BeatOutcome.UNSATISFIED

    value = row.value if row is not None else 0
    return BeatOutcome.SUCCESS if value >= beat.required_standing else BeatOutcome.UNSATISFIED


def _evaluate_npc_regard_at_least(beat: Beat, sheet: CharacterSheet) -> BeatOutcome:
    """A named NPC's regard for this character meets the threshold (#3570).

    Reads ``NpcRegard`` from the NPC's primary persona toward the character's
    primary persona, the row ``record_npc_regard_event`` writes for the stake
    ``npc_regard_delta`` and the ``SHIFT_NPC_REGARD`` pool effect. A missing row
    is 0. A nulled NPC, a missing persona on either side, or a null threshold
    leaves the beat waiting (UNSATISFIED, never FAILURE).
    """
    from world.npc_services.constants import RegardTargetType  # noqa: PLC0415
    from world.npc_services.models import NpcRegard  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415

    if beat.required_standing is None or beat.required_npc_sheet_id is None:
        return BeatOutcome.UNSATISFIED
    try:
        pc_persona = sheet.primary_persona
        npc_persona = beat.required_npc_sheet.primary_persona
    except Persona.DoesNotExist:
        return BeatOutcome.UNSATISFIED
    row = NpcRegard.objects.filter(
        holder_persona=npc_persona,
        target_type=RegardTargetType.PERSONA,
        target_persona=pc_persona,
        ended_at__isnull=True,
    ).first()
    value = row.value if row is not None else 0
    return BeatOutcome.SUCCESS if value >= beat.required_standing else BeatOutcome.UNSATISFIED


def _evaluate_achievement_held(beat: Beat, sheet: CharacterSheet) -> BeatOutcome:
    """Evaluate an ACHIEVEMENT_HELD predicate."""
    if beat.required_achievement is None:
        return BeatOutcome.UNSATISFIED
    held = sheet.cached_achievements_held
    return BeatOutcome.SUCCESS if beat.required_achievement in held else BeatOutcome.UNSATISFIED


def _evaluate_condition_held(beat: Beat, sheet: CharacterSheet) -> BeatOutcome:
    """Evaluate a CONDITION_HELD predicate."""
    if beat.required_condition_template is None:
        return BeatOutcome.UNSATISFIED
    active = sheet.cached_active_condition_templates
    if beat.required_condition_template in active:
        return BeatOutcome.SUCCESS
    return BeatOutcome.UNSATISFIED


def _evaluate_codex_entry_unlocked(beat: Beat, sheet: CharacterSheet) -> BeatOutcome:
    """Evaluate a CODEX_ENTRY_UNLOCKED predicate.

    Codex knowledge is tracked per RosterEntry (character-level ownership, not
    per-player). If the sheet has no RosterEntry, the character cannot have
    codex knowledge and the predicate is UNSATISFIED.
    """
    from world.codex.constants import CodexKnowledgeStatus  # noqa: PLC0415
    from world.codex.models import CharacterCodexKnowledge  # noqa: PLC0415

    if beat.required_codex_entry is None:
        return BeatOutcome.UNSATISFIED

    try:
        roster_entry = sheet.roster_entry
    except RosterEntry.DoesNotExist:
        return BeatOutcome.UNSATISFIED

    known = CharacterCodexKnowledge.objects.filter(
        roster_entry=roster_entry,
        entry=beat.required_codex_entry,
        status=CodexKnowledgeStatus.KNOWN,
    ).exists()
    return BeatOutcome.SUCCESS if known else BeatOutcome.UNSATISFIED


def _evaluate_story_at_milestone(beat: Beat) -> BeatOutcome:
    """Evaluate a STORY_AT_MILESTONE predicate.

    Dispatches on beat.referenced_milestone_type to per-milestone helpers.
    """
    from world.stories.services.progress import get_active_progress_for_story  # noqa: PLC0415

    if beat.referenced_story is None:
        return BeatOutcome.UNSATISFIED

    milestone = beat.referenced_milestone_type

    if milestone == StoryMilestoneType.STORY_RESOLVED:
        return _milestone_story_resolved(beat)

    progress = get_active_progress_for_story(beat.referenced_story)
    if progress is None or progress.current_episode is None:
        return BeatOutcome.UNSATISFIED

    if milestone == StoryMilestoneType.CHAPTER_REACHED:
        return _milestone_chapter_reached(beat, progress.current_episode)
    if milestone == StoryMilestoneType.EPISODE_REACHED:
        return _milestone_episode_reached(beat, progress.current_episode)

    return BeatOutcome.UNSATISFIED


def _milestone_story_resolved(beat: Beat) -> BeatOutcome:
    """Check whether beat.referenced_story has COMPLETED status."""
    return (
        BeatOutcome.SUCCESS
        if beat.referenced_story.status == StoryStatus.COMPLETED
        else BeatOutcome.UNSATISFIED
    )


def _milestone_chapter_reached(beat: Beat, current_episode: Episode) -> BeatOutcome:
    """Check whether the current episode is at or past beat.referenced_chapter."""
    if beat.referenced_chapter is None:
        return BeatOutcome.UNSATISFIED
    current_chapter = current_episode.chapter
    if current_chapter.story_id != beat.referenced_chapter.story_id:
        return BeatOutcome.UNSATISFIED
    return (
        BeatOutcome.SUCCESS
        if current_chapter.order >= beat.referenced_chapter.order
        else BeatOutcome.UNSATISFIED
    )


def _milestone_episode_reached(beat: Beat, current_episode: Episode) -> BeatOutcome:
    """Check whether the current episode is at or past beat.referenced_episode."""
    if beat.referenced_episode is None:
        return BeatOutcome.UNSATISFIED
    current_chapter = current_episode.chapter
    ref_chapter = beat.referenced_episode.chapter
    if current_chapter.story_id != ref_chapter.story_id:
        return BeatOutcome.UNSATISFIED
    if current_chapter.order > ref_chapter.order:
        return BeatOutcome.SUCCESS
    if current_chapter.order == ref_chapter.order:
        return (
            BeatOutcome.SUCCESS
            if current_episode.order >= beat.referenced_episode.order
            else BeatOutcome.UNSATISFIED
        )
    return BeatOutcome.UNSATISFIED


def _evaluate_aggregate_beat(beat: Beat) -> BeatOutcome:
    """Evaluate an AGGREGATE_THRESHOLD beat by summing its contribution ledger.

    Used exclusively by record_aggregate_contribution. Does not require a
    StoryProgress argument because aggregate beats read the ledger directly.
    """
    if beat.required_points is None:
        return BeatOutcome.UNSATISFIED
    total = AggregateBeatContribution.objects.total_for_beat(beat)
    return BeatOutcome.SUCCESS if total >= beat.required_points else BeatOutcome.UNSATISFIED


def _character_level(sheet: CharacterSheet) -> int:
    """Return the character's current level.

    Delegates to ``CharacterSheet.current_level`` which is a cached_property
    walking ``CharacterClassLevel`` records. First call populates the cache;
    repeat calls within the same request/transaction are free.
    """
    return sheet.current_level


def _current_roster_entry(sheet: CharacterSheet) -> RosterEntry | None:
    """Return the RosterEntry for this sheet, or None if one doesn't exist.

    RosterEntry is OneToOne to CharacterSheet (via character_sheet FK on
    RosterEntry), accessible as sheet.roster_entry via the reverse relation.
    Returns None when no RosterEntry has been created (valid for test/NPC
    characters that haven't gone through the roster workflow).
    """
    try:
        return sheet.roster_entry
    except RosterEntry.DoesNotExist:
        return None


# ---------------------------------------------------------------------------
# Consequence pool helpers (Task 13: beat resolution wiring)
# ---------------------------------------------------------------------------


def _pool_for_outcome(beat: Beat, outcome: BeatOutcome) -> ConsequencePool | None:
    """Return the ConsequencePool for this outcome, or None when unset."""
    return {
        BeatOutcome.SUCCESS: beat.success_consequences,
        BeatOutcome.FAILURE: beat.failure_consequences,
        BeatOutcome.EXPIRED: beat.expired_consequences,
    }.get(outcome)


def _pool_has_legend_award(pool: ConsequencePool) -> bool:
    """Return True when any consequence in the pool (including parent) has a LEGEND_AWARD effect."""
    from world.checks.consequence_resolution import resolve_pool_consequences  # noqa: PLC0415

    consequences = resolve_pool_consequences(pool)
    return any(c.effects.filter(effect_type="legend_award").exists() for c in consequences)


def _resolve_participants_for_pool(
    *,
    completion: BeatCompletion,
    progress: AnyStoryProgress | None,
    owner: str,
    explicit_participants: list[Persona] | None,
) -> list[Persona]:
    """Resolve the participant list for pool firing per spec §3.5.

    CHARACTER owner: the face worn + optional extras from explicit_participants.
    GROUP owner: use explicit_participants if provided; auto-derive from
        AggregateBeatContribution rows for AGGREGATE_THRESHOLD beats; empty list
        otherwise (will raise LegendAwardParticipantMissingError if pool needs it).
    GLOBAL owner: always empty (raises LegendAwardScopeError if pool needs it).
    """
    if owner == StoryOwner.CHARACTER:
        return _character_owner_participants(progress, explicit_participants)
    if owner == StoryOwner.GROUP:
        return _group_owner_participants(completion, explicit_participants)
    # GLOBAL: no auto-derived participants.
    return []


def _character_owner_participants(
    progress: AnyStoryProgress | None,
    explicit_participants: list[Persona] | None,
) -> list[Persona]:
    """Resolve CHARACTER-owned pool participants: the face worn (#5403) plus optional extras."""
    if progress is None:
        return list(explicit_participants) if explicit_participants else []
    face = worn_persona_of_sheet(progress.character_sheet)
    participants: list[Persona] = [] if face is None else [face]
    if explicit_participants:
        participants.extend(explicit_participants)
    return participants


def _group_owner_participants(
    completion: BeatCompletion,
    explicit_participants: list[Persona] | None,
) -> list[Persona]:
    """Resolve GROUP-owned pool participants.

    Uses explicit_participants when provided; otherwise auto-derives from the
    AggregateBeatContribution ledger for AGGREGATE_THRESHOLD beats; otherwise
    returns an empty list (the pool guard raises later if it needs participants).
    """
    if explicit_participants is not None:
        return list(explicit_participants)
    # Auto-derive for AGGREGATE_THRESHOLD: every face that contributed.
    if completion.beat.predicate_type == BeatPredicateType.AGGREGATE_THRESHOLD:
        return _derive_aggregate_participants(completion.beat)
    # GM_MARKED without explicit list → empty (pool guard checks later).
    return []


def _expiry_participants(progress: AnyStoryProgress, owner: str) -> list[Persona]:
    """Who an expiry credits: the character, or the table's present members.

    GROUP owner has no completing character to derive from, so the table's
    members whose membership is still open stand in (#3558 Decision 7). A character with
    two faces seated is listed once, under the face seated first (#5849).
    GLOBAL owner credits nobody. CHARACTER owner returns [] deliberately:
    _character_owner_participants already prepends the face
    progress.character_sheet wears, so returning it here too would double it in the
    resolved participant list (stake writers/reward lines iterate participants
    and would double-apply, e.g. subject_standing_delta).
    """
    if owner == StoryOwner.CHARACTER:
        return []
    if owner == StoryOwner.GROUP:
        from world.gm.models import GMTableMembership  # noqa: PLC0415

        memberships = GMTableMembership.objects.filter(
            table=progress.gm_table, left_at__isnull=True
        ).select_related("persona")
        faces: dict[int, Persona] = {}
        for membership in memberships.order_by("pk"):
            faces.setdefault(membership.persona.character_sheet_id, membership.persona)
        return list(faces.values())
    return []


def _derive_aggregate_participants(beat: Beat) -> list[Persona]:
    """The face each contributing character first contributed under (#5403).

    One face per character, so wearing several never pays twice. A row with no face recorded
    falls back to the primary persona; a sheet with neither is skipped. Used for GROUP-owned
    AGGREGATE_THRESHOLD pools where participants are not explicitly supplied.
    """
    from world.scenes.constants import PersonaType  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415

    shown: dict[int, Persona | None] = {}
    rows = AggregateBeatContribution.objects.filter(beat=beat).select_related("persona")
    for row in rows.order_by("pk"):
        shown[row.character_sheet_id] = shown.get(row.character_sheet_id) or row.persona
    derived: list[Persona] = []
    for sheet_id, face in shown.items():
        persona = (
            face
            or Persona.objects.filter(
                character_sheet_id=sheet_id, persona_type=PersonaType.PRIMARY
            ).first()
        )
        if persona is not None:
            derived.append(persona)
    return derived


def _maybe_fire_pool_on_completion(  # noqa: PLR0913
    *,
    completion: BeatCompletion,
    progress: AnyStoryProgress | None,
    owner: str,
    explicit_participants: list[Persona] | None = None,
    outcome_tier: CheckOutcome | None = None,
    skip_effect_types: frozenset[str] = frozenset(),
    encounter: CombatEncounter | None = None,
) -> None:
    """Fire the consequence pool matching the completion's outcome, if any.

    Called after BeatCompletion creation inside the existing atomic transaction.
    Handles participant resolution and LEGEND_AWARD requirement guards per spec.

    Args:
        completion: The just-created BeatCompletion row.
        progress: The active progress record (may be None for AGGREGATE path when
            no group progress was found).
        owner: The story owner string (StoryOwner.CHARACTER / GROUP / GLOBAL).
        explicit_participants: Caller-supplied Persona list; semantics vary by owner:
            - CHARACTER: extra personas to credit alongside the primary persona.
            - GROUP: the explicit participant list (required for LEGEND_AWARD pools).
            - GLOBAL: ignored.
        outcome_tier: When set, fires the pool at the best authored tier not
            exceeding this CheckOutcome via apply_pool_for_tier and
            clamp_tier_to_pool (graded completion path, #3559). When None (the
            existing GM-marked / auto-evaluated / aggregate paths), every row
            in the pool fires via apply_pool_deterministically - unchanged
            behavior.
        skip_effect_types: forwarded to _fire_pool_with_context (an expiry
            completion passes {EffectType.LEGEND_AWARD}: expiry earns no legend).
    """
    pool = _pool_for_outcome(completion.beat, completion.outcome)
    if pool is None:
        return

    participants = _resolve_participants_for_pool(
        completion=completion,
        progress=progress,
        owner=owner,
        explicit_participants=explicit_participants,
    )
    _fire_pool_with_context(
        pool=pool,
        beat=completion.beat,
        progress=progress,
        owner=owner,
        participants=participants,
        outcome_tier=outcome_tier,
        skip_effect_types=skip_effect_types,
        encounter=encounter,
    )


def _check_legend_award_guards(
    *, pool: ConsequencePool, owner: str, participants: list[Persona], skipping_legend: bool
) -> None:
    """Refuse a pool whose LEGEND_AWARD could not be attributed to anyone.

    Skipped wholesale when LEGEND_AWARD is being skipped anyway: the effect will
    not fire, so there is nothing for the guards to protect.
    """
    from world.societies.exceptions import (  # noqa: PLC0415
        LegendAwardParticipantMissingError,
        LegendAwardScopeError,
    )

    if skipping_legend or not _pool_has_legend_award(pool):
        return
    if owner == StoryOwner.GLOBAL:
        raise LegendAwardScopeError
    if not participants:
        raise LegendAwardParticipantMissingError


def _resolution_character(
    *, owner: str, progress: AnyStoryProgress | None, participants: list[Persona]
) -> ObjectDB:
    """The character a ResolutionContext hangs off.

    CHARACTER owner uses the sheet driving the progress; GROUP and GLOBAL fall
    back to the first participant's. When neither resolves we hand back an
    unsaved stub: ResolutionContext requires a non-None character, and this path
    is only reached for pools with no character-targeted effects (LEGEND_AWARD is
    participant-targeted), so the stub is never read for identity.
    """
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    character = None
    if owner == StoryOwner.CHARACTER and progress is not None:
        character = progress.character_sheet.character
    elif participants and participants[0].character_sheet_id:
        character = participants[0].character_sheet.character
    return character if character is not None else ObjectDB()


def _apply_pool(
    *,
    pool: ConsequencePool,
    context: ResolutionContext,
    beat: Beat,
    outcome_tier: CheckOutcome | None,
    skip_effect_types: frozenset[str],
) -> None:
    """Fire the pool: clamped to the rolled tier, or deterministically when untiered."""
    from world.checks.consequence_resolution import (  # noqa: PLC0415
        apply_pool_deterministically,
        apply_pool_for_tier,
        clamp_tier_to_pool,
    )

    if outcome_tier is None:
        apply_pool_deterministically(
            pool=pool, context=context, skip_effect_types=skip_effect_types
        )
        return
    fired = clamp_tier_to_pool(pool, outcome_tier)
    if fired is None:
        logger.info(
            "Pool %s has no %s-polarity row for tier %s on beat %s; nothing fires.",
            pool.pk,
            "success" if outcome_tier.success_level > 0 else "failure",
            outcome_tier.pk,
            beat.pk,
        )
        return
    apply_pool_for_tier(
        pool=pool, outcome_tier=fired, context=context, skip_effect_types=skip_effect_types
    )


def _fire_pool_with_context(  # noqa: PLR0913
    *,
    pool: ConsequencePool,
    beat: Beat,
    progress: AnyStoryProgress | None,
    owner: str,
    participants: list[Persona],
    outcome_tier: CheckOutcome | None = None,
    skip_effect_types: frozenset[str] = frozenset(),
    encounter: CombatEncounter | None = None,
) -> None:
    """Guard, contextualize, and fire one consequence pool for a beat.

    The shared core of beat-completion pool firing, extracted (#1770 PR2) so
    per-stake resolution (world.stories.services.stake_resolution) fires a
    StakeResolution's pool with exactly the same guards, ResolutionContext
    construction, and tier-aware application as the beat-level pools.

    ``skip_effect_types``: effect types to leave unfired (an expiry completion
    passes ``{EffectType.LEGEND_AWARD}``: expiry earns no legend, ADR-0066).
    """
    from world.checks.constants import EffectType  # noqa: PLC0415
    from world.checks.types import ResolutionContext  # noqa: PLC0415

    _check_legend_award_guards(
        pool=pool,
        owner=owner,
        participants=participants,
        skipping_legend=EffectType.LEGEND_AWARD in skip_effect_types,
    )
    context = ResolutionContext(
        character=_resolution_character(owner=owner, progress=progress, participants=participants),
        beat=beat,
        story=beat.episode.chapter.story,
        scene=None,
        participants=participants,
        outcome_tier=outcome_tier,
        encounter=encounter,
    )
    _apply_pool(
        pool=pool,
        context=context,
        beat=beat,
        outcome_tier=outcome_tier,
        skip_effect_types=skip_effect_types,
    )
