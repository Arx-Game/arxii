"""``event invite`` as typed, through the command handler (#5403)."""

from django.test import TestCase, tag

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.events.factories import EventFactory, EventHostFactory
from world.events.models import EventInvitation
from world.roster.factories import RosterTenureFactory
from world.scenes.factories import PersonaFactory


@tag("regression")
class EventInviteTwoWordNameTests(TestCase):
    """A host types a name with a space in it."""

    def test_a_two_word_name_is_one_invite_target(self) -> None:
        """Regression for #5403."""
        account = AccountFactory()
        sheet = CharacterSheetFactory()
        RosterTenureFactory(roster_entry__character_sheet=sheet, player_data__account=account)
        host = sheet.character
        host.db_account = account
        host.save()
        event = EventFactory()
        EventHostFactory(event=event, persona=sheet.primary_persona)
        target = PersonaFactory(name="Tester Birch")

        host.execute_cmd(
            f"event invite {event.pk} persona=Tester Birch by={sheet.primary_persona.name}"
        )

        invitation = EventInvitation.objects.get(event=event)
        self.assertEqual(invitation.target_persona, target)
        self.assertEqual(invitation.invited_by, sheet.primary_persona)
