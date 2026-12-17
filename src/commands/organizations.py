"""Organization membership lifecycle telnet command — the `org <subverb>` namespace (#1511).

Mirrors `CmdDuel` and `CmdCombat`: a single namespace routes the lifecycle
verbs through the shared `dispatch_player_action` seam so the telnet path and
web path converge on the same actions. `favor`/`disfavor` (#3290) reuse the
same routing for the leader standing-declaration action.

Also home to `CmdAppeal` (#3293) — appeals to organizations. A sibling
namespace, not a subverb of `org`, since its default (unlabelled) grammar
lodges an appeal rather than listing subverbs (mirrors `CmdPact`'s shape).
"""

from __future__ import annotations

from actions.definitions.org_appeals import (
    ListAppealsAction,
    LodgeAppealAction,
    ResolveAppealAction,
    SignonAppealAction,
    WithdrawAppealAction,
)
from actions.definitions.organizations import (
    OrgApplyAction,
    OrgDemoteAction,
    OrgExpelAction,
    OrgInviteAction,
    OrgJoinAction,
    OrgLeaveAction,
    OrgPromoteAction,
)
from actions.definitions.standing_declarations import DisfavorMemberAction, FavorMemberAction
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdOrg(ArxCommand):
    """Manage organization membership and leader standing declarations.

    Invite, promote, demote and expel name a person in the room and the organization they
    act in. Favor and disfavor name any person you know, and take a public citation.
    """

    key = "org"
    locks = "cmd:all()"
    forms = (
        Form("<target> in <organization>", OrgInviteAction, sub_verb="invite"),
        Form("<organization>", OrgApplyAction, sub_verb="apply"),
        Form("<organization>", OrgJoinAction, sub_verb="join"),
        Form("<organization>", OrgLeaveAction, sub_verb="leave"),
        Form("<target> in <organization>", OrgPromoteAction, sub_verb="promote"),
        Form("<target> in <organization>", OrgDemoteAction, sub_verb="demote"),
        Form("<target> in <organization>", OrgExpelAction, sub_verb="expel"),
        Form("<target> in <organization>=<citation>", FavorMemberAction, sub_verb="favor"),
        Form("<target> in <organization>=<citation>", DisfavorMemberAction, sub_verb="disfavor"),
    )


class CmdAppeal(ArxCommand):
    """Appeal to an organization for aid, and manage those appeals (#3293).

    Any character may lodge an appeal, even without membership. Only an
    organization's members (any rank) and the petitioner may list or read one;
    only a member with resolution standing (or staff) may resolve one.
    """

    key = "appeal"
    locks = "cmd:all()"
    forms = (
        Form("<organization> [title=<title>] [body=<body>]", LodgeAppealAction),
        Form("<organization>", ListAppealsAction, sub_verb="list"),
        Form("<appeal> [note=<note>]", SignonAppealAction, sub_verb="signon"),
        Form("<appeal> [answer=<answer>]", ResolveAppealAction, sub_verb="resolve"),
        Form("<appeal>", WithdrawAppealAction, sub_verb="withdraw"),
    )
