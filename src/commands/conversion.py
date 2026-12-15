"""Telnet command for the public-conversion offer inbox (#2361).

Account-scoped, not character-scoped — mirrors commands/seance.py exactly.
Only the PC-officiated conversion route (Ratified amendment #1a) mints an
offer; the self-officiated solo route needs no consent surface at all.
"""

from commands.command import ArxCommand

_ACCEPT_KEY = "accept conversion"
_DECLINE_KEY = "decline conversion"


class CmdConversion(ArxCommand):  # noqa: COMMAND_FORMS - an account command: it answers a conversion offer for the account, so there is no acting character
    """Answer a pending public-conversion offer.

    Usage:
        accept conversion              - list your pending conversion offers
        accept conversion <id>         - accept the offer (converts you inwardly too)
        decline conversion <id>        - decline the offer

    Accepting via telnet always converts you sincerely (heart and public act
    together) — the lip-service option is web-only for now, since there's no
    telnet syntax slot for it yet. Use the web client's dialog to convert
    publicly without converting inwardly.
    """

    key = _ACCEPT_KEY
    aliases = [_DECLINE_KEY]
    locks = "cmd:all()"
    help_category = "Social"
    action = None

    def func(self) -> None:
        from actions.definitions.ceremonies import RespondConversionOfferAction  # noqa: PLC0415

        rest = (self.args or "").strip()
        accepting = self.cmdstring != _DECLINE_KEY
        if not rest:
            if accepting:
                self._show_offers()
            else:
                self.msg("Usage: decline conversion <id>")
            return
        try:
            offer_id = int(rest)
        except ValueError:
            self.msg("That's not a valid offer id.")
            return
        result = RespondConversionOfferAction().run(
            actor=None,
            account=self.account,
            offer_id=offer_id,
            accept=accepting,
            sincere=True,
        )
        if result.message:
            self.msg(result.message)

    def _show_offers(self) -> None:
        from world.ceremonies.services import pending_conversion_offers_for_account  # noqa: PLC0415

        offers = pending_conversion_offers_for_account(self.account)
        if not offers:
            self.msg("No conversion rite is waiting on your answer.")
            return
        lines = ["Pending conversion offers:"]
        for offer in offers:
            honoree = offer.ceremony_honoree.shown_name
            location = offer.ceremony_honoree.ceremony.location.objectdb.db_key
            being = offer.ceremony_honoree.ceremony.presented_being.name
            lines.append(f"  [{offer.pk}] {honoree}, called to {being} at {location}")
        self.msg("\n".join(lines))
