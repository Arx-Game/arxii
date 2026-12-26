"""Telnet command for the seance manifestation-offer inbox (#2393).

Account-scoped, not character-scoped — the caller may have no puppeted
character at all (a retired honoree answering their own offer).
"""

from commands.command import ArxCommand

_ACCEPT_KEY = "accept seance"
_DECLINE_KEY = "decline seance"


class CmdSeance(ArxCommand):  # noqa: COMMAND_FORMS - an account command: it answers a seance offer for the account, so there is no acting character
    """Answer a pending seance's call to speak again.

    Usage:
        accept seance              - list your pending seance offers
        accept seance <id>         - answer the seance's call
        decline seance <id>        - decline the seance's call

    A retired character's account still receives these; you don't need to
    be playing anyone to answer.
    """

    key = _ACCEPT_KEY
    aliases = [_DECLINE_KEY]
    locks = "cmd:all()"
    help_category = "Social"
    action = None

    def func(self) -> None:
        from actions.definitions.ceremonies import RespondSeanceOfferAction  # noqa: PLC0415

        rest = (self.args or "").strip()
        accepting = self.cmdstring != _DECLINE_KEY
        if not rest:
            if accepting:
                self._show_offers()
            else:
                self.msg("Usage: decline seance <id>")
            return
        try:
            offer_id = int(rest)
        except ValueError:
            self.msg("That is not a valid offer number.")
            return
        result = RespondSeanceOfferAction().run(
            actor=None,
            account=self.account,
            offer_id=offer_id,
            accept=accepting,
        )
        if result.message:
            self.msg(result.message)

    def _show_offers(self) -> None:
        from world.ceremonies.services import pending_seance_offers_for_account  # noqa: PLC0415

        offers = pending_seance_offers_for_account(self.account)
        if not offers:
            self.msg("You have no seance offers.")
            return
        lines = ["Pending seance offers:"]
        for offer in offers:
            honoree = offer.ceremony_honoree.shown_name
            location = offer.ceremony_honoree.ceremony.location.objectdb.db_key
            lines.append(f"  [{offer.pk}] {honoree}, called at {location}")
        self.msg("\n".join(lines))
