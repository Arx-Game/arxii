"""The one-time look roll and the stored rolls it shares with identify (#5403).

A viewer gets one roll against a face per scene, or per day where there is no scene. A face
is the persona being worn and any kit disguise on it. ``LookResult`` keeps the success level;
which details a success shows is drawn from that row, so reading it again gives the same
answer.

For whoever shows a character to someone (look, glance, the sheet), pass the returned
``AppearanceReveal`` to ``resolve_appearance``. Pass them the ``FaceRead`` the render
composes from, so the face is read once:

- ``look_reveal`` for a look the player chose: rolls once, when there is something to reveal.
- ``glance_reveal`` for every other read: never rolls and writes nothing.
- ``sight_reveal`` for the look a cast sight answers: no roll and nothing stored.

The caller has already established that the viewer can see the target.

A failed look is silent: the roll records no Legend, spends no once-only bonus, and nothing
tells anyone that something is hidden.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
import random
from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from core_management.permissions import is_staff_observer
from evennia_extensions.cached_property import pop_cached_rows
from world.checks.perception_services import perception_check_type, resolve_perception_check
from world.forms.constants import LookResultKind
from world.forms.models import CharacterForm, LookOutcomeAward, LookResult
from world.forms.services.appearance import FaceRead
from world.forms.services.identification import disguise_sight_ease, presented_disguise_kind
from world.forms.types import NOTHING_REVEALED, AppearanceReveal
from world.progression.services.skill_development import get_character_path_level
from world.scenes.level_services import scene_for_character

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType
    from world.scenes.models import Persona, Scene

#: What the target privately reads on noticing a look that saw through (call 86). ``name`` is
#: the persona the viewer is wearing, never the character behind it.
NOTICED_LINE = "{name} is looking at you very closely."

#: The owner's and staff's read of a character: they never roll.
SEES_EVERYTHING = AppearanceReveal(everything=True)


@dataclass(frozen=True)
class LookKey:
    """What one stored roll is for: a viewer, a face as presented, and this scene or day."""

    viewer: CharacterSheet
    persona: Persona
    disguise_form: CharacterForm | None
    scene: Scene | None

    def _lookup(self, kind: str) -> dict[str, object]:
        return {
            "viewer": self.viewer,
            "persona": self.persona,
            "disguise_form": self.disguise_form,
            "scene": self.scene,
            "day": None if self.scene is not None else timezone.localdate(),
            "kind": kind,
        }

    def stored(self, kind: str) -> LookResult | None:
        """The roll already made for this key, if any, from the viewer's cached rolls."""
        lookup = self._lookup(kind)
        persona_id = self.persona.pk
        form_id = self.disguise_form.pk if self.disguise_form is not None else None
        scene_id = self.scene.pk if self.scene is not None else None
        return next(
            (
                row
                for row in self.viewer.cached_look_results
                if row.persona_id == persona_id
                and row.disguise_form_id == form_id
                and row.scene_id == scene_id
                and row.day == lookup["day"]
                and row.kind == kind
            ),
            None,
        )

    def store(self, kind: str, success_level: int) -> tuple[LookResult, bool]:
        """Keep a roll, and say whether this call kept it. A roll already kept wins."""
        kept, created = LookResult.objects.get_or_create(
            **self._lookup(kind), defaults={"success_level": success_level}
        )
        if not created:
            # A row the viewer's cached rolls missed: read them again next time.
            pop_cached_rows(type(self.viewer), self.viewer.pk, "cached_look_results")
        # The look that wrote the roll reads the viewer's rolls again now, and again once
        # the write commits (after the save's own pop), so the next look reads none (#5403).
        viewer = self.viewer
        _loaded = viewer.cached_look_results  # reading it fills the cached list
        transaction.on_commit(lambda: viewer.cached_look_results)
        return kept, created


def look_key(viewer_sheet: CharacterSheet, target_sheet: CharacterSheet) -> LookKey | None:
    """The key for ``viewer_sheet`` reading ``target_sheet`` as presented now.

    The scene is the one the viewer is playing in. None when the target has no persona.
    """
    from world.scenes.models import Persona  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    try:
        persona = active_persona_for_sheet(target_sheet)
    except Persona.DoesNotExist:
        return None
    state = target_sheet.form_state_or_none
    return LookKey(
        viewer=viewer_sheet,
        persona=persona,
        disguise_form=state.active_fake_overlay if state is not None else None,
        scene=scene_for_character(viewer_sheet.character),
    )


def forget_disguise_rolls(disguise_form: CharacterForm) -> None:
    """Drop the stored rolls against a kit disguise that is being put on (call 75).

    Every kit a character uses fills the same DISGUISE form, so the form alone cannot tell
    one application from the next. Editing a worn disguise must not call this.
    """
    LookResult.objects.filter(disguise_form=disguise_form).delete()


def chance_for_success_level(success_level: int) -> int:
    """The percent chance each hidden detail shows at ``success_level`` (call 85).

    A failure (``success_level`` below 0) shows nothing, and so does an outcome that staff
    gave no ``LookOutcomeAward`` row. A Partial Success (0) follows the staff table.
    """
    if success_level < 0:
        return 0
    # The authored table, kept whole in the identity map: asking again costs nothing.
    chances = [
        award.detail_chance_percent
        for award in LookOutcomeAward.objects.cached_all("outcome_tier")
        if award.outcome_tier.success_level == success_level
    ]
    return max(chances, default=0)


def drawn_detail_keys(keys: Iterable[str], *, success_level: int, seed: str) -> frozenset[str]:
    """Which of ``keys`` a roll at ``success_level`` shows.

    Each key is drawn on its own from ``seed``, so the same roll always shows the same
    details, in any process, and a higher chance only adds to them.
    """
    return _draw(keys, chance=chance_for_success_level(success_level), seed=seed)


def _draw(keys: Iterable[str], *, chance: int, seed: str) -> frozenset[str]:
    if not chance:
        return frozenset()
    return frozenset(
        key
        for key in keys
        if random.Random(f"{seed}:{key}").randrange(100) < chance  # noqa: S311 - game RNG
    )


def sees_everything(viewer_sheet: CharacterSheet, target_sheet: CharacterSheet) -> bool:
    """Whether the viewer reads all of the character: herself, or staff."""
    return viewer_sheet.pk == target_sheet.pk or is_staff_observer(viewer_sheet.character)


def _stored_reveal(result: LookResult, keys: Iterable[str]) -> AppearanceReveal:
    return AppearanceReveal(
        keys=drawn_detail_keys(keys, success_level=result.success_level, seed=f"look:{result.pk}")
    )


def glance_reveal(
    viewer_sheet: CharacterSheet,
    target_sheet: CharacterSheet,
    *,
    face: FaceRead | None = None,
) -> AppearanceReveal:
    """What an earlier look found about the face worn now. Never rolls (call 89).

    ``face`` is the target's face worn now, from a caller that renders it. A roll that
    shows nothing reads nothing of the face.
    """
    if sees_everything(viewer_sheet, target_sheet):
        return SEES_EVERYTHING
    key = look_key(viewer_sheet, target_sheet)
    if key is None:
        return NOTHING_REVEALED
    stored = key.stored(LookResultKind.LOOK)
    if stored is None:
        return NOTHING_REVEALED
    chance = chance_for_success_level(stored.success_level)
    if not chance:
        return NOTHING_REVEALED
    face = face or FaceRead(target_sheet, key.persona)
    return AppearanceReveal(
        keys=_draw(face.revealable_keys, chance=chance, seed=f"look:{stored.pk}")
    )


def look_reveal(
    viewer_sheet: CharacterSheet,
    target_sheet: CharacterSheet,
    *,
    face: FaceRead | None = None,
) -> AppearanceReveal:
    """What a look shows ``viewer_sheet``, rolling once if there is something to reveal.

    The roll is Perception at Normal for the target's level, eased by the viewer's eye for
    the kind of disguise worn (calls 83, 84). With nothing to reveal there is no roll and no
    row. When the new roll shows something, the target may notice (call 86).
    """
    if sees_everything(viewer_sheet, target_sheet):
        return SEES_EVERYTHING
    face = face or FaceRead(target_sheet)
    # No persona worn is no key; nothing to reveal needs no key, so its scene is not read.
    if face.persona is None or not face.revealable_keys:
        return NOTHING_REVEALED
    revealable = face.revealable_keys
    key = look_key(viewer_sheet, target_sheet)
    if key is None:
        return NOTHING_REVEALED
    stored = key.stored(LookResultKind.LOOK)
    if stored is not None:
        return _stored_reveal(stored, revealable)
    # A missing check type must not turn a look into an error only a hidden thing raises.
    check_type = perception_check_type()
    if check_type is None:
        return NOTHING_REVEALED
    target = target_sheet.character
    result = resolve_perception_check(
        viewer_sheet,
        level=get_character_path_level(target),
        scene=key.scene,
        ease=disguise_sight_ease(viewer_sheet, presented_disguise_kind(target)),
        silent=True,
        check_type=check_type,
    )
    kept, created = key.store(LookResultKind.LOOK, result.success_level)
    reveal = _stored_reveal(kept, revealable)
    # A look that found the roll already kept leaves the notice to the call that kept it.
    if created and reveal.keys:
        _target_may_notice(key, target_sheet, check_type)
    return reveal


def sight_reveal(
    viewer_sheet: CharacterSheet,
    target_sheet: CharacterSheet,
    *,
    success_level: int,
    draw_seed: int,
    face: FaceRead | None = None,
) -> AppearanceReveal:
    """What the one look a cast sight answers shows (calls 90, 91).

    The cast already made the check, so nothing is rolled here. The result is for this look
    only and is not stored; what an ordinary look found earlier is included.

    Args:
        viewer_sheet: the character with the sight up.
        target_sheet: the character looked at.
        success_level: how well the cast succeeded (``ConditionInstance.cast_success_level``).
        draw_seed: a number that stays the same for this sight, such as the pk of its
            ``ConditionInstance``, so asking twice draws the same details.
        face: the target's face worn now, from a caller that renders it.
    """
    face = face or FaceRead(target_sheet)
    earlier = glance_reveal(viewer_sheet, target_sheet, face=face)
    if earlier.everything:
        return earlier
    key = look_key(viewer_sheet, target_sheet)
    if key is None:
        return earlier
    chance = chance_for_success_level(success_level)
    if not chance:
        return earlier
    drawn = _draw(face.revealable_keys, chance=chance, seed=f"sight:{draw_seed}:{key.persona.pk}")
    return AppearanceReveal(keys=earlier.keys | drawn)


def _target_may_notice(key: LookKey, target_sheet: CharacterSheet, check_type: CheckType) -> None:
    """The target rolls Perception against a look that saw through (call 86).

    Silent like the look. A viewer the target cannot perceive is never named, and neither
    is one whose face the target blocked or IC-muted.
    """
    from world.conditions.services import can_perceive  # noqa: PLC0415
    from world.roster.services.npc_lending import current_player_of  # noqa: PLC0415
    from world.scenes.interaction_services import narrate_privately  # noqa: PLC0415
    from world.scenes.mute_services import account_ids_hiding_ic_rows  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    viewer = key.viewer.character
    target = target_sheet.character
    if not can_perceive(target, viewer):
        return
    looker = active_persona_for_sheet(key.viewer)
    # The line is kept, so the target's player is asked about as well as whoever is
    # puppeting the target now.
    player = current_player_of(target_sheet)
    readers = {target.db_account_id, player.pk if player is not None else None} - {None}
    if readers & account_ids_hiding_ic_rows(looker):
        return
    result = resolve_perception_check(
        target_sheet,
        level=get_character_path_level(viewer),
        scene=key.scene,
        silent=True,
        check_type=check_type,
    )
    if result.success_level <= 0:
        return
    narrate_privately(target, NOTICED_LINE.format(name=looker.name), scene=key.scene)
