"""Telnet command for the wedding consent-offer inbox (#2358).

Account-scoped, not character-scoped — mirrors ``commands/seance.py`` exactly:
the officiant's ``ceremony/wedding`` start action creates one offer per spouse
honoree, and either spouse's account answers it here (or via the web).
"""

from commands.command import ArxCommand

_ACCEPT_KEY = "accept wedding"
_DECLINE_KEY = "decline wedding"


class CmdWedding(ArxCommand):  # noqa: COMMAND_FORMS - an account command: it answers a wedding offer for the account, so there is no acting character
    """Answer a pending wedding's consent prompt.

    Usage:
        accept wedding              - list your pending wedding consent offers
        accept wedding <id>         - consent to the marriage
        decline wedding <id>        - decline (aborts the whole ceremony)

    Both spouses must accept before the officiant can complete the rite;
    the union and marriage pact are not created until then.
    """

    key = _ACCEPT_KEY
    aliases = [_DECLINE_KEY]
    locks = "cmd:all()"
    help_category = "Social"
    action = None

    def func(self) -> None:
        from actions.definitions.ceremonies import RespondWeddingConsentOfferAction  # noqa: PLC0415

        rest = (self.args or "").strip()
        accepting = self.cmdstring != _DECLINE_KEY
        if not rest:
            if accepting:
                self._show_offers()
            else:
                self.msg("Usage: decline wedding <id>")
            return
        try:
            offer_id = int(rest)
        except ValueError:
            self.msg("That is not a valid offer number.")
            return
        result = RespondWeddingConsentOfferAction().run(
            actor=None,
            account=self.account,
            offer_id=offer_id,
            accept=accepting,
        )
        if result.message:
            self.msg(result.message)

    def _show_offers(self) -> None:
        from world.ceremonies.services import (  # noqa: PLC0415
            pending_wedding_consent_offers_for_account,
        )

        offers = pending_wedding_consent_offers_for_account(self.account)
        if not offers:
            self.msg("You have no wedding offers.")
            return
        lines = ["Pending wedding consent offers:"]
        for offer in offers:
            honoree = offer.ceremony_honoree.shown_name
            location = offer.ceremony_honoree.ceremony.location.objectdb.db_key
            lines.append(f"  [{offer.pk}] {honoree}, wedding at {location}")
        self.msg("\n".join(lines))
