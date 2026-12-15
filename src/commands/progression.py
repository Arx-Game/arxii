"""Progression telnet commands: training allocation and unlock purchase.

``train skill`` and ``progression`` read their lines through forms and run thin actions over
``ManageTrainingAction``, ``AnswerMentoringAction`` and ``PurchaseUnlockAction`` (the actions
the web ViewSets dispatch). All business logic lives in those actions and the service
functions they call.
"""

from __future__ import annotations

from actions.definitions.progression import (
    AcceptMentoringAction,
    AddSkillTrainingAction,
    AddSpecializationTrainingAction,
    DeclineMentoringAction,
    ListMentoringRequestsAction,
    ListTrainingAction,
    ListUnlocksAction,
    PurchaseClassUnlockAction,
    PurchaseLanguageBreakthroughAction,
    PurchaseSkillBreakthroughAction,
    PurchaseThreadUnlockAction,
    RemoveTrainingAction,
    StopMentoringAction,
    UpdateTrainingAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdTraining(ArxCommand):
    """Manage your weekly skill-training allocations.

    `train skill` lists your allocations and what is left of your action points. `ap=<n>` is
    the action points to reserve. A skill or a specialization is named or numbered. Naming a
    mentor with `mentor=<name>` only asks her: the training counts as unmentored until she
    agrees. On `update`, leaving `mentor=` out keeps the mentor and the `/clear_mentor` switch
    takes it away. `requests` lists who asked you to teach and who you teach, `accept` and
    `decline` answer request number <n> of that list, and `stop` ends teaching a student, named
    as `<name>` or `<name>/<skill>`.
    """

    key = "train skill"
    locks = "cmd:all()"
    takes_switches = True
    action = ListTrainingAction()
    forms = (
        Form("", ListTrainingAction),
        Form("", ListTrainingAction, sub_verb="list"),
        Form("<skill> [mentor=<mentor>]", AddSkillTrainingAction, sub_verb="add"),
        Form("<specialization> [mentor=<mentor>]", AddSpecializationTrainingAction, sub_verb="add"),
        Form("<allocation> [mentor=<mentor>]", UpdateTrainingAction, sub_verb="update"),
        Form("<allocation>", RemoveTrainingAction, sub_verb="remove"),
        Form("", ListMentoringRequestsAction, sub_verb="requests"),
        Form("<request>", AcceptMentoringAction, sub_verb="accept"),
        Form("<request>", DeclineMentoringAction, sub_verb="decline"),
        Form("<student>", StopMentoringAction, sub_verb="stop"),
    )


class CmdProgressionUnlock(ArxCommand):
    """Browse and purchase progression unlocks with XP.

    `progression` lists your XP and the unlocks you can buy: class-level, thread XP-lock,
    skill-breakthrough and language-breakthrough. `progression unlock class <number>`
    purchases a class-level unlock. `progression unlock thread <number> level=<n>` purchases a
    thread XP-lock boundary. `progression unlock skill <skill>` purchases a skill breakthrough,
    which clears an XP-boundary plateau so training resumes (#2115), and `progression unlock
    language <language>` a language breakthrough (#4090).
    """

    key = "progression"
    locks = "cmd:all()"
    action = ListUnlocksAction()
    forms = (
        Form("", ListUnlocksAction),
        Form("", ListUnlocksAction, sub_verb="unlocks"),
        Form("", ListUnlocksAction, sub_verb="list"),
        Form("class <unlock>", PurchaseClassUnlockAction, sub_verb="unlock"),
        Form("thread <thread>", PurchaseThreadUnlockAction, sub_verb="unlock"),
        Form("skill <skill>", PurchaseSkillBreakthroughAction, sub_verb="unlock"),
        Form("language <language>", PurchaseLanguageBreakthroughAction, sub_verb="unlock"),
    )
