"""Reading, finding and saving help entries (#5346).

Evennia's ``HelpEntry`` is the store. These functions are the one place the web reads
it through (so an entry's read lock is always respected) and the one place the web and
the admin write it through (so the text a save replaces is always kept).
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from evennia.help.models import HelpEntry
from evennia.utils.create import create_help_entry

from world.help.constants import DEFAULT_HELP_CATEGORY, HelpTextField
from world.help.models import HelpHoverText, HelpTextVersion

if TYPE_CHECKING:
    from collections.abc import Iterable

    from django.contrib.auth.base_user import AbstractBaseUser
    from django.contrib.auth.models import AnonymousUser
    from evennia.accounts.models import AccountDB

    from world.contributors.models import ContentContributor

#: Evennia stores an entry's aliases as tags of this type on the entry.
_ALIAS_TAG_TYPE = "alias"

_NAME_TAKEN = 'Another help entry already answers to "{name}".'


def normalize_name(name: str) -> str:
    """The form two names are compared in: case and surrounding spaces ignored."""
    return " ".join(name.split()).casefold()


def aliases_by_entry(entry_ids: Iterable[int]) -> dict[int, list[str]]:
    """Each entry's aliases, in one query. An entry with none is absent."""
    through = HelpEntry.db_tags.through
    rows = (
        through.objects.filter(helpentry_id__in=list(entry_ids), tag__db_tagtype=_ALIAS_TAG_TYPE)
        .order_by("tag__db_key")
        .values_list("helpentry_id", "tag__db_key")
    )
    found: dict[int, list[str]] = defaultdict(list)
    for entry_id, alias in rows:
        found[entry_id].append(alias)
    return dict(found)


def readable_help_entries(account: AbstractBaseUser | AnonymousUser) -> list[HelpEntry]:
    """Every help entry the web may show ``account``: its read and view locks both pass.

    Telnet ``help`` reads an entry by name when its ``read`` lock passes
    (``CmdHelp.can_read_topic``) and lists it when its ``view`` lock passes
    (``can_list_topic``). The web list is that index and also carries each entry's
    mouse-over text, so the web asks for both: an entry staff hid from the index with a
    ``view`` lock is not listed, linked or readable here. An entry with neither lock is
    open to all.
    """
    entries = HelpEntry.objects.order_by("db_help_category", "db_key")
    return [
        entry
        for entry in entries
        if entry.access(account, "read", default=True)
        and entry.access(account, "view", default=True)
    ]


def _by_name(entries: Iterable[HelpEntry]) -> dict[str, HelpEntry]:
    """Every name and alias these entries answer to, a name winning over an alias.

    Two queries however many entries or names: the entries, then all their aliases.
    """
    candidates = list(entries)
    aliases = aliases_by_entry(entry.pk for entry in candidates)
    found: dict[str, HelpEntry] = {}
    for entry in candidates:
        for alias in aliases.get(entry.pk, ()):
            found.setdefault(normalize_name(alias), entry)
    for entry in candidates:
        found[normalize_name(entry.db_key)] = entry
    return found


def _match(name: str, entries: Iterable[HelpEntry]) -> HelpEntry | None:
    wanted = normalize_name(name)
    if not wanted:
        return None
    return _by_name(entries).get(wanted)


def find_help_entry(
    name: str, account: AbstractBaseUser | AnonymousUser | None = None
) -> HelpEntry | None:
    """The entry whose name or alias is ``name``, a name winning over an alias.

    With ``account`` only entries that account may read are searched; without one,
    every entry is (the staff editor and the rename guard need to see them all).
    """
    if account is None:
        return _match(name, HelpEntry.objects.order_by("db_key"))
    return _match(name, readable_help_entries(account))


def name_conflict(names: Iterable[str], *, entry: HelpEntry | None = None) -> str | None:
    """The first of ``names`` another entry already answers to, or None.

    ``entry`` is the entry being saved, which may keep its own name and aliases. Every
    name is checked against one lookup, so a save with many aliases costs no more queries.
    """
    owners = _by_name(HelpEntry.objects.order_by("db_key"))
    for name in names:
        other = owners.get(normalize_name(name))
        if other is not None and (entry is None or other.pk != entry.pk):
            return name
    return None


def keep_text_version(
    entry: HelpEntry, field: str, old: str, new: str, account: AccountDB | None
) -> None:
    """Keep ``old`` as an earlier version when a save replaces it with different words."""
    if old != new:
        HelpTextVersion.keep(entry.pk, field, old, saved_by=account)


def hover_text_of(entry: HelpEntry) -> str:
    """The entry's mouse-over text, empty when it has none."""
    row = HelpHoverText.objects.filter(entry=entry).first()
    return row.text if row is not None else ""


def set_aliases(entry: HelpEntry, aliases: Iterable[str]) -> None:
    """Make ``aliases`` the entry's aliases, dropping any that repeats its own name."""
    own = normalize_name(entry.db_key)
    wanted = {" ".join(alias.split()) for alias in aliases}
    wanted = {alias for alias in wanted if alias and normalize_name(alias) != own}
    entry.aliases.clear()
    for alias in sorted(wanted):
        entry.aliases.add(alias)


def _credit(hover: HelpHoverText, contributor: ContentContributor | None) -> None:
    if contributor is None:
        return
    hover.written_by = contributor
    hover.written_on = timezone.now().date()


@transaction.atomic
def save_help_entry(  # noqa: PLR0913 - one argument per thing an entry holds
    *,
    entry: HelpEntry | None,
    name: str,
    text: str,
    hover_text: str,
    aliases: Iterable[str],
    account: AccountDB | None,
    contributor: ContentContributor | None,
) -> HelpEntry:
    """Create an entry, or change an existing one's words, keeping what it replaced.

    Writes the name, the two texts and the aliases and nothing else: an existing
    entry's lock and category are left exactly as they are. Raises ``ValidationError``
    before writing anything when another entry already answers to the name or to one
    of the aliases.
    """
    alias_list = list(aliases)
    taken = name_conflict([name, *alias_list], entry=entry)
    if taken is not None:
        raise ValidationError(_NAME_TAKEN.format(name=taken))

    if entry is None:
        entry = create_help_entry(name, text, category=DEFAULT_HELP_CATEGORY)
        if entry is None:
            # Evennia answers None when the exact name already exists.
            raise ValidationError(_NAME_TAKEN.format(name=name))
        hover = HelpHoverText(entry=entry)
    else:
        hover = HelpHoverText.objects.filter(entry=entry).first() or HelpHoverText(entry=entry)
        keep_text_version(entry, HelpTextField.TEXT, entry.db_entrytext, text, account)
        keep_text_version(entry, HelpTextField.HOVER, hover.text, hover_text, account)
        entry.db_key = name
        entry.db_entrytext = text
        entry.save()
    # Assigned after construction: a row sharing its entry's key may already be cached.
    hover.text = hover_text
    _credit(hover, contributor)
    hover.save()
    set_aliases(entry, alias_list)
    return entry


@transaction.atomic
def restore_help_text(
    version: HelpTextVersion,
    *,
    account: AccountDB | None,
    contributor: ContentContributor | None,
) -> HelpEntry:
    """Put an earlier version back. The text it replaces is kept as a version too."""
    entry = version.entry
    restoring_main = version.field == HelpTextField.TEXT
    return save_help_entry(
        entry=entry,
        name=entry.db_key,
        text=version.text if restoring_main else entry.db_entrytext,
        hover_text=hover_text_of(entry) if restoring_main else version.text,
        aliases=entry.aliases.all(),
        account=account,
        contributor=contributor,
    )


def heading_rename_conflict(old_words: str, new_words: str) -> str | None:
    """Why a heading reworded from ``old_words`` to ``new_words`` cannot keep its help.

    None when nothing stands in the way: no entry answers to the old words, the words
    did not really change, or the new words are free or already this entry's own.
    """
    entry = find_help_entry(old_words)
    if entry is None or not normalize_name(new_words):
        return None
    other = find_help_entry(new_words)
    if other is not None and other.pk != entry.pk:
        return _NAME_TAKEN.format(name=" ".join(new_words.split()))
    return None


def follow_heading_rename(old_words: str, new_words: str) -> HelpEntry | None:
    """Keep a reworded heading's help entry attached (owner ruling 2026-11-29).

    A heading finds its entry by its own words. When the heading's words change, the
    entry that answered to the old words is renamed to the new ones and the old name
    stays as an alias. Returns the entry it renamed, or None when there was nothing to
    do. Callers check ``heading_rename_conflict`` first; this raises the same message
    before writing anything if they did not.
    """
    conflict = heading_rename_conflict(old_words, new_words)
    if conflict is not None:
        raise ValidationError(conflict)
    entry = find_help_entry(old_words)
    new_name = " ".join(new_words.split())
    if entry is None or not new_name:
        return None
    if find_help_entry(new_name) is not None:
        # The new words already reach this entry, by its name or an alias.
        return None
    old_name = entry.db_key
    entry.db_key = new_name
    entry.save()
    entry.aliases.add(old_name)
    return entry


def staff_contributor(account: AccountDB) -> ContentContributor | None:
    """The contributor a staff save is credited to, linked on the spot when missing.

    The same rule the admin's table pastes follow (``paste_contributor``, owner ruling
    2026-11-07). An account whose name is already another account's contributor saves
    uncredited instead of being refused: the words still save and still keep versions.
    """
    # Imported here: world code does not load web.admin at import time.
    from web.admin.paste_common import paste_contributor  # noqa: PLC0415

    try:
        return paste_contributor(account)
    except ValueError:
        return None
