"""Gift/technique/thread-weaving acquisition telnet command — ``learn`` (#2116).

A single namespaced command reaches the three Actions in
``actions/definitions/gift_acquisition.py`` through the shared ``dispatch_player_action`` seam,
the same REGISTRY path the web uses. Bare ``learn``/``learn status`` shows a hub: open
``GiftUnlock`` rows (XP cost + purchased/missing status) and open teaching offers
(pitch/cost/teacher) for both techniques and thread-weaving. No business logic lives here —
all behavior lives in the Actions and the services they wrap.
"""

from __future__ import annotations

from actions.definitions.gift_acquisition import (
    AcceptTechniqueOfferAction,
    AcceptThreadWeavingOfferAction,
    LearningHubAction,
    PurchaseGiftUnlockAction,
)
from commands.command import DispatchCommand
from commands.syntax.forms import Form


class CmdLearn(DispatchCommand):
    """Spend XP to unlock gifts and accept teaching offers.

    Bare learn (or learn status) shows the open unlocks and offers. A gift is named by the
    gift's name or its unlock number, a technique offer by the technique's name or its offer
    number, and a thread-weaving offer by its unlock's name or its offer number, as the list
    shows them.
    """

    key = "learn"
    locks = "cmd:all()"
    forms = (
        Form("", LearningHubAction),
        Form("", LearningHubAction, sub_verb="status"),
        Form("<gift_unlock>", PurchaseGiftUnlockAction, sub_verb="gift"),
        Form("<offer>", AcceptTechniqueOfferAction, sub_verb="technique"),
        Form("<offer>", AcceptThreadWeavingOfferAction, sub_verb="thread"),
    )
