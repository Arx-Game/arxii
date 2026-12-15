"""
Character sheet display command for ArxII.

Provides the @sheet OOC command to display character demographic and descriptive data.
This is an account-level command for viewing character information out-of-character.
"""

from collections.abc import Sequence
from typing import Any, ClassVar

from evennia import Command

from commands.account.sheet_sections import SECTION_NAMES, SHEET_SECTIONS
from commands.command import split_switches
from commands.exceptions import CommandError
from world.roster.services.selection import selected_character
from world.scenes.known_faces import person_named_anywhere
from world.secrets.constants import (
    GOAL_ENTRY_NAMES,
    LIKE_ENTRY_NAMES,
    STRUGGLE_ENTRY_NAMES,
    all_of_entries,
)


def _marital_status_line(target: Any) -> str:
    """The character's marital status as the character knows it (#4232).

    Derived from the marriages in the kinship graph, never a stored field, and read
    with the character's own roster entry as the viewer, the way ``sheet/family``
    reads kin: a secret marriage the character has not learned of stays off the
    sheet, and a spouse the world believes dead reads as a widowing.
    """
    from world.roster.models import Kinsperson, RosterEntry  # noqa: PLC0415
    from world.roster.services.kinship import marital_status_of  # noqa: PLC0415

    sheet = target.character_sheet
    node = Kinsperson.objects.filter(sheet=sheet).first()
    try:
        viewer = sheet.roster_entry
    except RosterEntry.DoesNotExist:
        viewer = None
    return marital_status_of(node, viewer).label


def sheet_help() -> str:
    """The help a player reads for ``sheet``; it names the three kinds of entry by their
    own names."""
    entries = all_of_entries(LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES, GOAL_ENTRY_NAMES)
    return f"""
    Display character sheet information (OOC).

    The sheet is the hub for a character; **sections** hang off it (mirroring the web tabs).

    Usage:
        @sheet [character]            - the overview
        sheet/<section> [character]   - a section (e.g. sheet/secret)

    Bare ``sheet`` shows the demographic overview, with your {entries}.
    ``sheet/known <character>`` shows what another character is known for. ``sheet/secret``
    shows your secrets (or, with a character, the secrets you know about them).
    ``sheet/request`` submits, cancels, approves or denies sheet-update requests, as in
    ``sheet/request add <slug> justification=<text>``. More sections (renown, relationships,
    society standings, covenant, magic) join the same ``sheet/<section>`` pattern as they're built.

    Staff can view any character's overview. Players can only view overviews of characters they
    control; sections enforce their own visibility (e.g. you only see secrets you've learned).
    """


class CmdSheet(Command):  # ty: ignore[invalid-base] # noqa: COMMAND_FORMS - an account command: it shows an account its own characters, so there is no acting character
    # The help a player reads; ``sheet_help`` writes it.
    __doc__ = sheet_help()

    key = "@sheet"
    aliases: ClassVar[list[str]] = ["sheet"]
    locks = "cmd:all()"
    help_category = "Account"
    # Set by ``parse()``; the empty default covers a command built and run by hand.
    switches: Sequence[str] = ()

    def parse(self) -> None:
        """Split ``/secret`` off the arguments; Evennia's base ``Command`` never does."""
        self.switches, self.args = split_switches(self.args or "")

    def func(self) -> None:
        """Dispatch to a section (``sheet/<section>``) or show the overview."""
        section = next((switch for switch in self.switches if switch in SHEET_SECTIONS), None)
        if self.switches and section is None:
            self.caller.msg(
                f"No sheet section '{self.switches[0]}'. Sections: {', '.join(SECTION_NAMES)}."
            )
            return
        if section is not None:
            try:
                output = SHEET_SECTIONS[section](self)
            except CommandError as exc:
                self.caller.msg(str(exc))
                return
            if output:
                self.caller.msg("\n".join(output))
            return

        target = self._get_target_character()
        if not target:
            return

        if not self._validate_target_and_permissions(target):
            return

        sheet_data = target.item_data
        output = self._build_sheet_display(target, sheet_data)
        output.extend(self._sections_footer())
        self.caller.msg("\n".join(output))

    def _sections_footer(self) -> list[str]:
        """A pointer to the available sections (``sheet/<section>``), wrapped to telnet width.

        The label leads its own line and the section names wrap below it, so the list keeps
        fitting as new sections are added (one long line would blow past the ~80-col wrap).
        """
        import textwrap  # noqa: PLC0415

        names = textwrap.wrap(", ".join(SECTION_NAMES), width=72)
        return ["", "|wSections|n (sheet/<section>):", *(f"  {line}" for line in names)]

    def _account(self) -> Any:
        """The account behind the command.

        While a session puppets a character, Evennia hands every command the
        character as ``caller`` and the account as ``self.account``; out of
        character, ``caller`` is the account itself (#4232 fix-on-sight: the
        overview answered "You don't have any characters" to a puppeting
        player, since it read the puppet and the roster off the caller).
        """
        try:
            account = self.account
        except AttributeError:  # a test-built command with no session behind it
            account = None
        return account if account is not None else self.caller

    def _get_target_character(self) -> Any:
        """Get the target character for the sheet command."""
        from evennia.objects.models import ObjectDB  # noqa: PLC0415

        if self.args.strip():
            # Looking at another character
            return person_named_anywhere(self.caller, self.args.strip())[0]
        # Looking at own character: the puppet when the command runs as one, else the
        # character the account has selected (one account plays several; none is "first").
        if isinstance(self.caller, ObjectDB):
            return self.caller
        character = selected_character(self._account())
        if character is not None:
            return character
        self.caller.msg(
            "You don't have any characters to display a sheet for.",
        )
        return None

    def _validate_target_and_permissions(self, target: Any) -> bool:
        """Validate target is a character and check permissions."""
        # Check if target is actually a character
        try:
            sheet_data = target.sheet_data
        except AttributeError:
            self.caller.msg(f"{target.name} is not a character.")
            return False
        if sheet_data is None:
            self.caller.msg(f"{target.name} is not a character.")
            return False

        # Permission check - accounts can view sheets of their own characters
        # Staff can view any character's sheet
        # TODO: Add proper permission checking when trust system is implemented
        account = self._account()
        if not account.is_staff:
            # Non-staff can only view their own characters
            try:
                get_available_characters = account.get_available_characters
            except AttributeError:
                get_available_characters = None
            account_chars = get_available_characters() if get_available_characters else []
            if target not in account_chars:
                self.caller.msg(
                    "You can only view character sheets for your own characters.",
                )
                return False
        return True

    def _build_sheet_display(self, target: Any, sheet_data: Any) -> list[str]:
        """Build the complete sheet display."""
        output = []

        # Header
        output.extend(self._build_header(target, sheet_data))

        # Basic Information
        output.extend(self._build_basic_info(target, sheet_data))

        # Physical Characteristics
        output.extend(self._build_physical_characteristics(sheet_data))

        # Classes
        output.extend(self._build_classes_section(sheet_data))

        # Description
        output.extend(self._build_description(sheet_data))

        # Names
        output.extend(self._build_names_section(target, sheet_data))

        # Quote
        output.extend(self._build_quote_section(sheet_data))

        # Likes, struggles and goals
        output.extend(self._build_entries_section(target))

        # Background
        output.extend(self._build_background(sheet_data))

        # Staff-only sections
        if self._account().is_staff:
            output.extend(self._build_staff_sections(sheet_data))

        return output

    def _build_header(self, target: Any, sheet_data: Any) -> list[str]:
        """Build the header section."""
        display_name = sheet_data.get_display_name()
        if display_name != target.key:
            header = f"Character Sheet for {display_name} ({target.key})"
        else:
            header = f"Character Sheet for {target.key}"

        return [header, "=" * len(header), ""]

    def _build_basic_info(self, target: Any, sheet_data: Any) -> list[str]:
        """Build the basic information section."""
        output = ["|wBasic Information|n", "-" * 20]

        output.append(f"Age: {sheet_data.age}")

        output.append(f"Gender: {sheet_data.gender.title()}")
        output.append(f"Concept: {sheet_data.concept or 'None'}")
        if sheet_data.real_concept and self._account().is_staff:
            output.append(f"Real Concept: {sheet_data.real_concept} |r(staff only)|n")

        if sheet_data.family:
            output.append(f"Family: {sheet_data.family}")
        if sheet_data.vocation:
            output.append(f"Vocation: {sheet_data.vocation}")

        output.append(f"Social Rank: {sheet_data.social_rank}")
        output.append(f"Marital Status: {_marital_status_line(target)}")

        if sheet_data.birthday:
            output.append(f"Birthday: {sheet_data.birthday}")

        output.append("")
        return output

    def _build_physical_characteristics(self, sheet_data: Any) -> list[str]:
        """Build the physical characteristics section."""
        output = ["|wPhysical Characteristics|n", "-" * 25]

        # Each is read once: the handler composes the body afresh on every read.
        lines = (
            ("Eye Color", sheet_data.eye_color),
            ("Hair Color", sheet_data.hair_color),
            ("Height", sheet_data.height),
            ("Skin Tone", sheet_data.skin_tone),
        )
        characteristics = [f"{label}: {value}" for label, value in lines if value]

        if characteristics:
            output.extend(characteristics)
        else:
            output.append("No physical characteristics set.")

        output.append("")
        return output

    def _build_classes_section(self, sheet_data: Any) -> list[str]:
        """Build the character classes section."""
        classes = sheet_data.classes
        if not classes:
            return []

        output = ["|wClasses|n", "-" * 8]

        for class_level in classes:
            class_name = class_level.character_class.name
            level = class_level.level
            primary_marker = " |y(Primary)|n" if class_level.is_primary else ""
            elite_marker = " |g(Elite Eligible)|n" if class_level.is_elite_eligible else ""
            output.append(f"{class_name}: Level {level}{primary_marker}{elite_marker}")

        output.append("")
        return output

    def _build_description(self, sheet_data: Any) -> list[str]:
        """Build the description section."""
        description = sheet_data.get_display_description()
        if not description:
            return []

        output = ["|wDescription|n", "-" * 12]
        desc_lines = self._wrap_text(description, width=78)
        output.extend(desc_lines)
        output.append("")
        return output

    def _build_names_section(self, target: Any, sheet_data: Any) -> list[str]:
        """Build the names section."""
        names_section = []
        if sheet_data.longname and sheet_data.longname != target.key:
            names_section.append(f"Full Name: {sheet_data.longname}")
        if sheet_data.colored_name and sheet_data.colored_name != target.key:
            names_section.append(f"Colored Name: {sheet_data.colored_name}")

        # Check for active persona (alternate identities)
        primary_persona = sheet_data.get_primary_persona()
        if primary_persona and primary_persona.name != target.key:
            names_section.append(f"Active Persona: {primary_persona.name}")
            if (
                primary_persona.colored_name
                and primary_persona.colored_name != primary_persona.name
            ):
                names_section.append(f"Persona Colored Name: {primary_persona.colored_name}")

        if not names_section:
            return []

        output = ["|wNames|n", "-" * 6]
        output.extend(names_section)
        output.append("")
        return output

    def _build_quote_section(self, sheet_data: Any) -> list[str]:
        """Build the quote section."""
        if not sheet_data.quote:
            return []

        output = ["|wQuote|n", "-" * 6]
        quote_lines = self._wrap_text(f'"{sheet_data.quote}"', width=78)
        output.extend(quote_lines)
        output.append("")
        return output

    def _build_entries_section(self, target: Any) -> list[str]:
        """The character's likes, struggles and goals (#5381), each line as ``quirk`` and
        ``goal`` print it, with who can see an entry that is not private.

        The overview is read only by the character's own player and by staff
        (``_validate_target_and_permissions``), the two who read every entry on the web
        sheet; anyone else reads ``sheet/known <character>``. A kind with nothing
        written is left out, and so are hidden quirks.
        """
        from commands.goals import goal_list_lines  # noqa: PLC0415
        from commands.quirks import quirk_list_lines  # noqa: PLC0415

        sheet = target.character_sheet
        output = quirk_list_lines(sheet.quirk_rows, skip_empty=True)
        goals = sheet.goal_rows
        if goals:
            output.extend(goal_list_lines(sheet, goals))
        if output:
            output.append("")
        return output

    def _build_background(self, sheet_data: Any) -> list[str]:
        """Build the background section."""
        output = []
        TRUNCATE_SUFFIX_LENGTH = 3  # "..."

        # Background (condensed view)
        if sheet_data.background:
            output.append("|wBackground|n")
            output.append("-" * 11)
            background = sheet_data.background
            MAX_BACKGROUND_LENGTH = 200
            if len(background) > MAX_BACKGROUND_LENGTH:
                background = background[: MAX_BACKGROUND_LENGTH - TRUNCATE_SUFFIX_LENGTH] + "..."
            background_lines = self._wrap_text(background, width=78)
            output.extend(background_lines)
            output.append("")

        return output

    def _build_staff_sections(self, sheet_data: Any) -> list[str]:
        """Build staff-only sections."""
        output = []

        if sheet_data.obituary:
            output.append("|rObituary (Staff Only)|n")
            output.append("-" * 21)
            obit_lines = self._wrap_text(sheet_data.obituary, width=78)
            output.extend(obit_lines)
            output.append("")

        if sheet_data.additional_desc:
            output.append("|rAdditional Description (Staff Only)|n")
            output.append("-" * 35)
            additional_lines = self._wrap_text(sheet_data.additional_desc, width=78)
            output.extend(additional_lines)
            output.append("")

        return output

    def _wrap_text(self, text: str, width: int = 78) -> list[str]:
        """
        Simple text wrapping for better display.

        Args:
            text (str): Text to wrap
            width (int): Maximum line width

        Returns:
            list: List of wrapped lines
        """
        if not text:
            return []

        words = text.split()
        lines = []
        current_line: list[str] = []
        current_length = 0

        for word in words:
            # Check if adding this word would exceed width
            word_length = len(word)
            space_length = 1 if current_line else 0

            if current_length + space_length + word_length > width and current_line:
                # Start new line
                lines.append(" ".join(current_line))
                current_line = [word]
                current_length = word_length
            else:
                # Add to current line
                current_line.append(word)
                current_length += space_length + word_length

        # Don't forget the last line
        if current_line:
            lines.append(" ".join(current_line))

        return lines
