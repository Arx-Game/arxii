"""Telnet command family for ceremonies (#2289).

Thin dispatch onto the ceremony Actions — no business logic here (ADR-0001).
"""

from actions.definitions.ceremonies import (
    AbandonCeremonyAction,
    CeremonyOfferingAction,
    CeremonySpeechAction,
    FinishCeremonyAction,
    OpenBlessingAction,
    OpenConversionAction,
    OpenCoronationAction,
    OpenFuneralAction,
    OpenRiteAction,
    OpenSermonAction,
    OpenWeddingAction,
    ShowCeremonyAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdCeremony(ArxCommand):
    """Conduct a ceremony, a rite bookending freeform RP.

    The rite is performed in the name of your public worship unless ``=<being>``
    names another (coronation's ``=`` instead names the title being solemnized).
    Space form (``ceremony funeral …``) works too. A wedding does not complete
    until both spouses accept the officiant's prompt (see ``accept``/``decline``).
    """

    key = "ceremony"
    takes_switches = True
    aliases = ["ceremonies"]
    locks = "cmd:all()"
    help_category = "Social"
    action = ShowCeremonyAction()
    forms = (
        Form("", ShowCeremonyAction),
        Form("", ShowCeremonyAction, sub_verb="show"),
        Form("<honorees>[=<being>]", OpenFuneralAction, sub_verb="funeral"),
        Form("[=<being>]", OpenFuneralAction, sub_verb="funeral"),
        Form("<honorees>[=<being>]", OpenBlessingAction, sub_verb="blessing"),
        Form("[=<being>]", OpenBlessingAction, sub_verb="blessing"),
        Form("<honorees>[=<being>]", OpenSermonAction, sub_verb="sermon"),
        Form("[=<being>]", OpenSermonAction, sub_verb="sermon"),
        Form("<honorees>[=<being>]", OpenWeddingAction, sub_verb="wedding"),
        Form("[=<being>]", OpenWeddingAction, sub_verb="wedding"),
        Form("<honorees>=<title>", OpenCoronationAction, sub_verb="coronation"),
        Form("<honorees>[=<being>]", OpenConversionAction, sub_verb="conversion"),
        Form("[=<being>]", OpenConversionAction, sub_verb="conversion"),
        Form("<rite>[,<honorees>][=<being>]", OpenRiteAction, sub_verb="rite"),
        Form("<items>", CeremonyOfferingAction, sub_verb="offering"),
        Form("<speaker>[=<honoree>]", CeremonySpeechAction, sub_verb="speech"),
        Form("", FinishCeremonyAction, sub_verb="finish"),
        Form("", AbandonCeremonyAction, sub_verb="abandon"),
    )
