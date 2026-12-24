"""Story telnet namespace: a player's own stories, the GM lifecycle and custody (#1495, #1853).

Every sub-verb reads its line through a form and reaches an action whose ``run()`` holds the
check of who may and the story service it calls (#5350): the GM lifecycle in
``actions/definitions/gm_stories.py`` and ``gm_story.py``, the rest in
``actions/definitions/story_commands.py``. Bare ``story`` and ``story list`` are the player's
own active stories; the others are gated there by the story's Lead GM, its owner or staff, as
the web route for the same act is.
"""

from __future__ import annotations

from actions.definitions.gm_stories import (
    CompleteStoryAction,
    MarkBeatAction,
    PromoteEpisodeAction,
    ResolveEpisodeAction,
    StartStoryAction,
)
from actions.definitions.gm_story import AdvanceClockAction
from actions.definitions.story_commands import (
    ClearanceDenyAction,
    ClearanceEscalateAction,
    ClearanceGrantAction,
    ClearanceListAction,
    ClearancePendingAction,
    ClearanceRequestAction,
    ClearanceRequestProtectedAction,
    ClearanceResolveDenyAction,
    ClearanceResolveGrantAction,
    ClearanceRevokeAction,
    CrossoverAcceptAction,
    CrossoverDeclineAction,
    CrossoverInviteAction,
    CrossoverListAction,
    CrossoverPendingAction,
    CrossoverWithdrawAction,
    StoryBeatsAction,
    StoryListAction,
    StoryProtectAddAction,
    StoryProtectListAction,
    StoryProtectRemoveAction,
    StoryReviewStatusAction,
    StoryScopeAction,
    StorySignoffAction,
    StorySurrenderAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form

_PROTECT = "protect"
_CLEARANCE = "clearance"
_CROSSOVER = "crossover"


class CmdStory(ArxCommand):
    """Manage your stories, their episodes and beats, and the custody of what they protect.

    Bare ``story`` lists your active stories. A story, an episode, a beat, a protection, a
    clearance or an invite is typed by the number its listing prints. The Lead GM of a story,
    or staff, starts it on an episode, resolves its episodes, promotes them, marks beats and
    completes it.
    ``story protect`` guards a character, an item, a faction, a place or a custom subject
    against harm, and ``story clearance`` is how another GM asks to touch it: a subject is
    typed ``kind=<kind> subject=<name>``, where an item is its number and a faction is
    ``kind=org`` or ``kind=society`` when a name matches both. ``story crossover`` invites
    another GM's story into a shared event. ``story clock`` moves the running beat's scene
    clock on.
    """

    key = "story"
    aliases = ()
    locks = "cmd:all()"
    forms = (
        Form("", StoryListAction),
        Form("", StoryListAction, sub_verb="list"),
        Form("<episode>", StoryBeatsAction, sub_verb="beats"),
        Form("<beat>=<subject>", StorySignoffAction, sub_verb="signoff"),
        Form("<story>", CompleteStoryAction, sub_verb="complete"),
        Form("<episode>", StartStoryAction, sub_verb="start"),
        Form("<episode> [notes=<notes>]", ResolveEpisodeAction, sub_verb="resolve"),
        Form("<episode>=<maturity>", PromoteEpisodeAction, sub_verb="promote"),
        Form("<beat>=<outcome> [notes=<notes>]", MarkBeatAction, sub_verb="mark"),
        Form("", AdvanceClockAction, sub_verb="clock"),
        Form("<by>", AdvanceClockAction, sub_verb="clock"),
        Form(
            "<story> add subject=<subject> [beat=<beat>] [notes=<notes>]",
            StoryProtectAddAction,
            sub_verb=_PROTECT,
        ),
        Form("<story> remove <protected>", StoryProtectRemoveAction, sub_verb=_PROTECT),
        Form("<story> list", StoryProtectListAction, sub_verb=_PROTECT),
        Form(
            "request subject=<subject> [story=<story>] [message=<message>]",
            ClearanceRequestAction,
            sub_verb=_CLEARANCE,
        ),
        Form(
            "request protected=<protected> [story=<story>] [message=<message>]",
            ClearanceRequestProtectedAction,
            sub_verb=_CLEARANCE,
        ),
        Form("grant <clearance> [note=<note>]", ClearanceGrantAction, sub_verb=_CLEARANCE),
        Form("deny <clearance> [note=<note>]", ClearanceDenyAction, sub_verb=_CLEARANCE),
        Form("escalate <clearance>", ClearanceEscalateAction, sub_verb=_CLEARANCE),
        Form(
            "resolve <clearance> grant [note=<note>]",
            ClearanceResolveGrantAction,
            sub_verb=_CLEARANCE,
        ),
        Form(
            "resolve <clearance> deny [note=<note>]",
            ClearanceResolveDenyAction,
            sub_verb=_CLEARANCE,
        ),
        Form("revoke <clearance>", ClearanceRevokeAction, sub_verb=_CLEARANCE),
        Form("list", ClearanceListAction, sub_verb=_CLEARANCE),
        Form("list pending", ClearancePendingAction, sub_verb=_CLEARANCE),
        Form(
            "invite <event> story=<story> [episode=<episode>] [message=<message>]",
            CrossoverInviteAction,
            sub_verb=_CROSSOVER,
        ),
        Form(
            "accept <invite> [episode=<episode>] [note=<note>]",
            CrossoverAcceptAction,
            sub_verb=_CROSSOVER,
        ),
        Form("decline <invite> [note=<note>]", CrossoverDeclineAction, sub_verb=_CROSSOVER),
        Form("withdraw <invite>", CrossoverWithdrawAction, sub_verb=_CROSSOVER),
        Form("list", CrossoverListAction, sub_verb=_CROSSOVER),
        Form("list pending", CrossoverPendingAction, sub_verb=_CROSSOVER),
        Form("<story>=<scope>", StoryScopeAction, sub_verb="scope"),
        Form("<story>", StoryReviewStatusAction, sub_verb="review-status"),
        Form("<story>", StorySurrenderAction, sub_verb="surrender"),
    )
