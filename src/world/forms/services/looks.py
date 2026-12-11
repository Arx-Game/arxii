"""The one roll per scene a viewer makes against a face or a thing (#5403, #5423).

A viewer gets one roll against a face per scene, or per day where there is no scene. A face
is the persona being worn and any kit disguise on it. A thing is an item instance. The look,
every study and identify read the same ``LookResult``: which details a success shows is
drawn from that row, so reading it again gives the same answer.

For whoever shows a character to someone (look, glance, the sheet), pass the returned
``AppearanceReveal`` to ``resolve_appearance``. Pass them the ``FaceRead`` the render
composes from, so the face is read once:

- ``world.forms.services.study.read_look`` for a look the player chose: rolls once, when
  there is something to reveal or a sense to read with.
- ``glance_reveal`` for every other read: never rolls and writes nothing.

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
from world.forms.models import CharacterForm, LookOutcomeAward, LookResult
from world.forms.services.appearance import FaceRead
from world.forms.services.identification import disguise_sight_ease, presented_disguise_kind
from world.forms.types import NOTHING_REVEALED, AppearanceReveal
from world.progression.services.skill_development import get_character_path_level
from world.scenes.action_constants import DifficultyChoice
from world.scenes.level_services import scene_for_character

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType
    from world.items.models import ItemInstance
    from world.scenes.models import Persona, Scene

#: What the target privately reads on noticing a look that saw through (call 86). ``name`` is
#: the persona the viewer is wearing, never the character behind it.
NOTICED_LINE = "{name} is looking at you very closely."

#: The owner's and staff's read of a character: they never roll.
SEES_EVERYTHING = AppearanceReveal(everything=True)


@dataclass(frozen=True)
class LookKey:
    """What one stored roll is for: a viewer, a face as presented or a thing, and this
    scene or day. Exactly one of ``persona`` and ``item`` is set."""

    viewer: CharacterSheet
    persona: Persona | None
    disguise_form: CharacterForm | None
    scene: Scene | None
    item: ItemInstance | None = None

    def _lookup(self) -> dict[str, object]:
        return {
            "viewer": self.viewer,
            "persona": self.persona,
            "item_instance": self.item,
            "disguise_form": self.disguise_form,
            "scene": self.scene,
            "day": None if self.scene is not None else timezone.localdate(),
        }

    def stored(self) -> LookResult | None:
        """The roll already made for this key, if any, from the viewer's cached rolls."""
        persona_id = self.persona.pk if self.persona is not None else None
        item_id = self.item.pk if self.item is not None else None
        form_id = self.disguise_form.pk if self.disguise_form is not None else None
        scene_id = self.scene.pk if self.scene is not None else None
        day = self._lookup()["day"]
        return next(
            (
                row
                for row in self.viewer.cached_look_results
                if row.persona_id == persona_id
                and row.item_instance_id == item_id
                and row.disguise_form_id == form_id
                and row.scene_id == scene_id
                and row.day == day
            ),
            None,
        )

    def store(self, success_level: int) -> tuple[LookResult, bool]:
        """Keep a roll, and say whether this call kept it. A roll already kept wins."""
        kept, created = LookResult.objects.get_or_create(
            **self._lookup(), defaults={"success_level": success_level}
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


def item_look_key(viewer_sheet: CharacterSheet, item: ItemInstance) -> LookKey:
    """The key for ``viewer_sheet`` studying ``item`` (#5423), in the scene she is playing in."""
    return LookKey(
        viewer=viewer_sheet,
        persona=None,
        disguise_form=None,
        scene=scene_for_character(viewer_sheet.character),
        item=item,
    )


def forget_disguise_rolls(disguise_form: CharacterForm) -> None:
    """Drop the stored rolls against a kit disguise that is being put on (call 75).

    Every kit a character uses fills the same DISGUISE form, so the form alone cannot tell
    one application from the next. Editing a worn disguise must not call this.
    """
    LookResult.objects.filter(disguise_form=disguise_form).delete()


def chance_for_success_level(success_level: int) -> int:
    """The percent chance each hidden detail shows at ``success_level`` (call 85).

    A failure (``success_level`` below 0) shows nothing. A Partial Success (0) and better
    follow the staff table: the highest authored outcome at or below the level, so a level a
    sight raised past the best outcome reads that outcome's chance (#5423). A level with no
    authored row at or below it shows nothing.
    """
    if success_level < 0:
        return 0
    # The authored table, kept whole in the identity map: asking again costs nothing.
    rows = [
        award
        for award in LookOutcomeAward.objects.cached_all("outcome_tier")
        if 0 <= award.outcome_tier.success_level <= success_level
    ]
    if not rows:
        return 0
    best = max(row.outcome_tier.success_level for row in rows)
    return max(row.detail_chance_percent for row in rows if row.outcome_tier.success_level == best)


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
    stored = key.stored()
    if stored is None:
        return NOTHING_REVEALED
    chance = chance_for_success_level(stored.success_level)
    if not chance:
        return NOTHING_REVEALED
    face = face or FaceRead(target_sheet, key.persona)
    return AppearanceReveal(
        keys=_draw(face.revealable_keys, chance=chance, seed=f"look:{stored.pk}")
    )


def roll_once(
    key: LookKey, *, level: int, ease: int = 0, check_type: CheckType | None = None
) -> tuple[LookResult | None, bool]:
    """The stored roll for ``key``, rolling it first if this is the first ask (#5423).

    The roll is Perception at Normal for ``level`` (the target's), eased by ``ease``. Silent:
    no Legend, no once-only bonus. Returns the row and whether this call made it; no row
    when the Perception check type is missing, so a hidden thing never turns a look into an
    error.
    """
    stored = key.stored()
    if stored is not None:
        return stored, False
    check_type = check_type or perception_check_type()
    if check_type is None:
        return None, False
    result = resolve_perception_check(
        key.viewer,
        level=level,
        scene=key.scene,
        ease=ease,
        silent=True,
        check_type=check_type,
    )
    return key.store(result.success_level)


def face_roll_once(key: LookKey, target_sheet: CharacterSheet) -> tuple[LookResult | None, bool]:
    """``roll_once`` for a face: at the target's level, eased by the viewer's eye for the kind
    of disguise worn (calls 83, 84). A stored roll is read without working out the ease, so a
    repeat look makes no query."""
    stored = key.stored()
    if stored is not None:
        return stored, False
    target = target_sheet.character
    return roll_once(
        key,
        level=get_character_path_level(target),
        ease=disguise_sight_ease(key.viewer, presented_disguise_kind(target)),
    )


def drawn_reveal(result: LookResult, keys: Iterable[str], success_level: int) -> AppearanceReveal:
    """The details of ``keys`` a reading of ``result`` at ``success_level`` shows.

    Seeded by the row, so the same roll always shows the same details, and a higher level
    (a sight raising the roll) only adds to them.
    """
    return AppearanceReveal(
        keys=_draw(keys, chance=chance_for_success_level(success_level), seed=f"look:{result.pk}")
    )


def target_may_notice(  # noqa: PLR0913 - keyword-only options of the one notice roll
    key: LookKey,
    target_sheet: CharacterSheet,
    *,
    line: str = NOTICED_LINE,
    word: str = DifficultyChoice.NORMAL,
    ease: int = 0,
    check_type: CheckType | None = None,
) -> None:
    """The target rolls Perception against a look or study that saw something (call 86).

    Silent like the look. A viewer the target cannot perceive is never named, and neither
    is one whose face the target blocked or IC-muted. ``line`` is filled with the name of the
    persona the viewer wears (``{name}``). ``word`` and ``ease`` make the roll harder or
    easier: a discreet study asks it at Hard (#5423).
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
    check_type = check_type or perception_check_type()
    if check_type is None:
        return
    result = resolve_perception_check(
        target_sheet,
        level=get_character_path_level(viewer),
        word=word,
        scene=key.scene,
        ease=ease,
        silent=True,
        check_type=check_type,
    )
    if result.success_level <= 0:
        return
    narrate_privately(target, line.format(name=looker.name), scene=key.scene)
