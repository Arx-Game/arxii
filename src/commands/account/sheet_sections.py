"""Telnet ``sheet/<section>`` views (#1334+) — the sheet's sections, mirroring the web tabs.

The character sheet is the hub; each **section** is a part of a character you reference off it
(secrets first; renown, relationships, society/org standings, covenant, magic etc. as they're
built). A section is a renderer ``(command) -> list[str]``; register it in ``SHEET_SECTIONS``
keyed by its switch name. Each section reads the same services as its web tab, so the two faces
can't drift. ``CmdSheet`` dispatches ``sheet/<section>`` here; bare ``sheet`` shows the overview.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from django.core.exceptions import ObjectDoesNotExist

from commands.exceptions import CommandError
from world.scenes.known_faces import person_named_anywhere
from world.scenes.services import active_persona_for_sheet

if TYPE_CHECKING:
    from django.db.models import QuerySet

    from world.character_sheets.models import CharacterSheet
    from world.character_sheets.types import (
        AuraData,
        GiftEntry,
        MotifSection,
        ResonanceBalanceEntry,
        TechniqueEntry,
    )
    from world.magic.types.technique_effects import (
        TechniqueFormPayload,
        TechniquePerkPayload,
        TechniquePricePayload,
    )
    from world.relationships.models import RelationshipLabel
    from world.roster.models import ParentageEdge as ParentageEdgeType
    from world.scenes.models import Persona
    from world.secrets.models import Secret, SecretKnowledge


@dataclass(frozen=True)
class SheetRequest:
    """What a section is asked about: the object the line was typed at, the account behind it
    and the text after the section (a character's name, or a request's own words)."""

    caller: Any
    account: Any
    args: str = ""


_UNKNOWN = "Unknown"
_NO_IDENTITY = "You have no active character to view sections with."


def _viewer_sheet(command: SheetRequest) -> CharacterSheet:
    """The viewing character's sheet: the puppet when the command runs as one, else the
    character the account has selected (#5288; ``account.puppet`` is a list under
    multisession mode). Raises ``CommandError`` when there is neither."""
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    from world.roster.services.selection import selected_character  # noqa: PLC0415

    caller = command.caller
    if isinstance(caller, ObjectDB):
        character = caller
    else:
        account = command.account if command.account is not None else caller
        character = selected_character(account)
    try:
        return character.sheet_data
    except (AttributeError, ObjectDoesNotExist) as exc:
        raise CommandError(_NO_IDENTITY) from exc


def _resolve_target(
    command: SheetRequest, name: str
) -> tuple[CharacterSheet | None, Persona | None]:
    """The sheet a typed name asks about, and the face when only the face was found.

    ``(None, None)`` when the search fails (already notified). A face is given back when the
    name belongs to somebody who shows another face now (#5403): the section then reads
    that face and never the one worn.
    """
    target, face = person_named_anywhere(command.caller, name)
    if face is not None:
        return face.character_sheet, face
    if target is None:
        return None, None
    try:
        return target.sheet_data, None
    except (AttributeError, ObjectDoesNotExist):
        command.caller.msg(f"{target} is not a character.")
        return None, None


def _render_secret_section(command: SheetRequest) -> list[str]:
    """The secrets section: your own secrets, or the ones you know about another character (#1334).

    Mirrors the web Secrets tab. Your own show in full; secrets about others render any layer you
    haven't uncovered as "Unknown". Scoped to the active (viewing) character.
    """
    from world.secrets.services import known_secrets_for, secrets_owned_by  # noqa: PLC0415

    viewer = _viewer_sheet(command)
    arg = (command.args or "").strip()
    if not arg:
        return _render_own(secrets_owned_by(viewer))
    entry = viewer.roster_entry
    if entry is None:
        raise CommandError(_NO_IDENTITY)
    sheet, face = _resolve_target(command, arg)
    if sheet is None:
        return []
    # The name searched finds one face, so the secrets listed are about that face and never
    # about another face of the same character (#5403).
    face = face or active_persona_for_sheet(sheet)
    return _render_known(known_secrets_for(entry, subject_persona=face))


def _anchor_summary(secret: Secret) -> str | None:
    """A one-line "the truth behind …" summary of a secret's act anchors (#1573), or None.

    One secret = one act; the act may surface through several records (legend / mission deed /
    scene), so they fold into a single context line — never implying several secrets.
    """
    parts: list[str] = []
    if secret.legend_deed_id:
        parts.append(f'the legend "{secret.legend_deed.title}"')
    if secret.mission_deed_id:
        parts.append("a recorded mission deed")
    if secret.scene_id:
        parts.append(secret.scene.name or f"scene #{secret.scene_id}")
    if not parts:
        return None
    return "The truth behind: " + ", ".join(parts)


def _render_own(secrets: QuerySet[Secret]) -> list[str]:
    rows = list(secrets)
    if not rows:
        return ["You have no secrets of your own."]
    lines = ["|wYour secrets:|n"]
    for secret in rows:
        category = secret.category.name if secret.category_id else _UNKNOWN
        lines.append(f"  |c[{secret.get_level_display()}]|n {secret.content}")
        lines.append(
            f"      Category: {category} | Consequences: {secret.consequences or _UNKNOWN}"
        )
        anchor = _anchor_summary(secret)
        if anchor:
            lines.append(f"      {anchor}")
    return lines


def _render_known(held_rows: QuerySet[SecretKnowledge]) -> list[str]:
    rows = list(held_rows)
    if not rows:
        return ["You know none of their secrets."]
    lines = ["|wSecrets you know:|n"]
    for held in rows:
        secret = held.secret
        category = (
            secret.category.name if (held.knows_category and secret.category_id) else _UNKNOWN
        )
        consequences = (
            secret.consequences if (held.knows_consequences and secret.consequences) else _UNKNOWN
        )
        lines.append(f"  |c[{secret.get_level_display()}]|n {secret.content}")
        lines.append(f"      Category: {category} | Consequences: {consequences}")
        anchor = _anchor_summary(secret)
        if anchor:
            lines.append(f"      {anchor}")
    return lines


def _render_renown_section(command: SheetRequest) -> list[str]:
    """The renown section: your standing — prestige, fame tier, society reputations (#676).

    Mirrors the web Renown tab (the owner's ``RenownPanel``) for your active character. Viewing
    another character's renown *card* (tiers only, from their perspective) is a follow-up.
    """
    from world.societies.renown_serializers import build_renown_payload  # noqa: PLC0415

    viewer = _viewer_sheet(command)
    return _format_renown(build_renown_payload(viewer.primary_persona))


def _format_renown(payload: dict) -> list[str]:
    fame = payload["fame"]
    prestige = payload["prestige"]
    lines = [
        f"|wRenown — {payload['persona_name']}|n",
        f"  Fame: {fame['tier_label']} ({fame['points']} pts)",
        (
            f"  Prestige: {prestige['total']}  (deeds {prestige['deeds']}, orgs {prestige['orgs']},"
            f" dwellings {prestige['dwellings']}, items {prestige['items']},"
            f" fashion {prestige['fashion']})"
        ),
    ]
    reputation = payload["reputation"]
    if reputation:
        lines.append("  Standing:")
        lines.extend(f"    {row['society_name']}: {row['tier']}" for row in reputation)
    else:
        lines.append("  Standing: none recorded.")
    return lines


def _render_relationships_section(command: SheetRequest) -> list[str]:
    """The relationships section: your side of each tie (#3957).

    Mirrors the telnet ``relationship list`` read: one line per side, its labels,
    pair depth, and claimed tier. Numeric gauges (scenes/invested/affection/conflict/AP)
    and the summary stay off this list — see ``relationship show <name|#>`` for detail.
    """
    from world.relationships.models import CharacterRelationship  # noqa: PLC0415

    viewer = _viewer_sheet(command)
    relationships = (
        CharacterRelationship.objects.filter(source=viewer)
        .select_related("target_persona", "target_companion")
        .order_by("-updated_at")
    )
    return _format_relationships(list(relationships))


def _label_text(label: RelationshipLabel) -> str:
    """``Lover`` (public), ``Lover (clandestine)``, ``Enemy (private)``, ``Friend (former)``."""
    from world.relationships.constants import LabelAwareness  # noqa: PLC0415

    if label.is_former:
        return f"{label.type.name} (former)"
    if label.awareness == LabelAwareness.PUBLIC:
        return label.type.name
    return f"{label.type.name} ({label.awareness})"


def _format_relationships(relationships: list) -> list[str]:
    """One line per side, with every side's labels read in ONE batched query."""
    from world.relationships.reads import labels_by_relationship_id  # noqa: PLC0415

    if not relationships:
        return ["You have no relationships recorded."]
    labels_by_id = labels_by_relationship_id(rel.pk for rel in relationships)
    lines = []
    for relationship in relationships:
        labels = [_label_text(label) for label in labels_by_id.get(relationship.pk, ())]
        label_text = ", ".join(labels) if labels else "no labels"
        lines.append(
            f"  {relationship.target_name}: {label_text} | depth {relationship.pair_depth()} "
            f"| tier {relationship.tier}"
        )
    return lines


def _render_standing_section(command: SheetRequest) -> list[str]:
    """The standing section: your formal positions in organizations (societies app).

    Your **organizational** standing — org memberships (with rank titles) and org reputations —
    scoped to your active persona. Distinct from ``sheet/renown`` (fame / prestige / *society*
    reputation); this is the formal-position view. Society standing lives on the renown section.
    """
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415
    from world.societies.models import (  # noqa: PLC0415
        OrganizationMembership,
        OrganizationReputation,
    )

    viewer = _viewer_sheet(command)
    persona = active_persona_for_sheet(viewer)
    memberships = list(
        OrganizationMembership.objects.active()
        .filter(persona=persona)
        .select_related("organization", "organization__org_type", "rank")
        .order_by("rank__tier", "organization__name")
    )
    reputations = list(
        OrganizationReputation.objects.filter(persona=persona)
        .select_related("organization")
        .order_by("organization__name")
    )
    return _format_standing(memberships, reputations)


def _format_standing(memberships: list, reputations: list) -> list[str]:
    if not memberships and not reputations:
        return ["You hold no organizational standing."]
    lines = ["|wYour standing:|n"]
    if memberships:
        lines.append("  Memberships:")
        for membership in memberships:
            tier = membership.rank.tier
            title = membership.organization.get_rank_title(tier)
            lines.append(f"    {membership.organization.name}: {title} (rank {tier})")
    if reputations:
        lines.append("  Reputation:")
        lines.extend(
            f"    {reputation.organization.name}: {reputation.get_tier().value.title()}"
            for reputation in reputations
        )
    return lines


def _render_covenant_section(command: SheetRequest) -> list[str]:
    """The covenant section: your covenant membership(s) and role (covenants app).

    Each active covenant assignment with its role, rank, and which one you're currently *engaged*
    in. Read-only — joining/role changes are covenant actions, not a sheet view.
    """
    from world.covenants.models import CharacterCovenantRole  # noqa: PLC0415

    viewer = _viewer_sheet(command)
    assignments = list(
        CharacterCovenantRole.objects.filter(character_sheet=viewer, left_at__isnull=True)
        .select_related("covenant", "covenant_role", "rank", "sworn_as")
        .order_by("covenant__name")
    )
    return _format_covenant(assignments)


def _format_covenant(assignments: list) -> list[str]:
    """Self-only, so every vow is listed; one sworn under another of your own faces
    says which (#4208), the way the web sheet does for a revealed viewer."""
    from world.scenes.constants import PersonaType  # noqa: PLC0415

    if not assignments:
        return ["You belong to no covenant."]
    lines = ["|wYour covenant:|n"]
    for assignment in assignments:
        rank = f", {assignment.rank.name}" if assignment.rank_id else ""
        engaged = " |g[engaged]|n" if assignment.engaged else ""
        face = assignment.sworn_as
        sworn = f" (as {face.name})" if face.persona_type != PersonaType.PRIMARY else ""
        name = assignment.covenant.name
        role = assignment.covenant_role.name
        lines.append(f"  {name}: {role}{rank}{sworn}{engaged}")
    return lines


def _render_titles_section(command: SheetRequest) -> list[str]:
    """The titles section: the earned, displayable titles your active character holds (#1522).

    Mirrors the web Titles tab. Titles are cosmetic — the mechanical reward attached to the
    achievement, not the title. Scoped to the active (viewing) character.
    """
    from world.achievements.models import PersonaTitle  # noqa: PLC0415

    viewer = _viewer_sheet(command)
    titles = list(
        PersonaTitle.objects.filter(persona=viewer.primary_persona)
        .select_related("reward", "legend_entry")
        .order_by("-earned_at")
    )
    return _format_titles(titles)


def _format_titles(titles: list) -> list[str]:
    if not titles:
        return ["You have earned no titles."]
    lines = ["|wYour titles:|n"]
    lines.extend(f"  {title.display_name}" for title in titles)
    return lines


def _render_crime_section(command: SheetRequest) -> list[str]:
    """The crime section (#1765): where your active persona is wanted, and for what.

    Mirrors the web Crime tab. Self-only by construction — it renders the *viewing*
    character's active persona and never accepts a target argument (heat is private
    risk information; see the #1765 leak table). Allegations show as recorded: a
    false accusation reads the same as a true one.
    """
    from world.justice.constants import tier_for_value  # noqa: PLC0415
    from world.justice.models import PersonaHeat  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    viewer = _viewer_sheet(command)
    persona = active_persona_for_sheet(viewer)
    if persona is None:
        raise CommandError(_NO_IDENTITY)
    rows = list(
        PersonaHeat.objects.filter(persona=persona, value__gt=0).select_related("area", "society")
    )
    if not rows:
        return ["So far as you know, no one is hunting you anywhere."]
    lines = [f"|wWanted — {persona.name}:|n"]
    for row in rows:
        tier = tier_for_value(row.value)
        deeds = [source.deed.title for source in row.sources.select_related("deed") if source.deed]
        alleged = f" — for: {', '.join(sorted(set(deeds)))}" if deeds else ""
        lines.append(f"  {row.area.name} ({row.society.name}) — {tier.label}{alleged}")
    return lines


def _render_distinction_section(command: SheetRequest) -> list[str]:
    """The distinctions section (#1446): the active character's distinctions.

    Mirrors the web Distinctions tab — both faces read ``_build_distinctions``. Self-only
    (privileged view): the owner sees gated entries with a ``(secret)`` marker; the web serves
    foreign viewers the filtered public list through the sheet serializer instead.
    """
    from world.character_sheets.serializers import (  # noqa: PLC0415
        _build_distinctions,
        get_character_sheet_queryset,
    )

    viewer = _viewer_sheet(command)
    sheet = get_character_sheet_queryset().get(pk=viewer.pk)
    entries = _build_distinctions(sheet, privileged=True)
    if not entries:
        return ["You have no distinctions."]
    lines = ["|wYour distinctions:|n"]
    for entry in entries:
        secret = " |m(secret)|n" if entry["is_secret"] else ""
        notes = f" — {entry['notes']}" if entry["notes"] else ""
        lines.append(f"  {entry['name']} (rank {entry['rank']}){secret}{notes}")
    return lines


def _form_label(form: TechniqueFormPayload) -> str:
    """One form's headline: what it is called and how to reach it.

    The base form is always castable as ``cast <tech> base``; a specialized form
    is reached with ``cast <tech> variant=<resonance>``, so the resonance name
    doubles as the token a player types.
    """
    if form["variant_id"] is None:
        return "base form"
    return f"{form['name']} ({form['resonance_name']})"


def _render_technique_forms(technique: TechniqueEntry) -> list[str]:
    """The caster's forms of one technique, plus every held thread perk (#2901, #4458).

    Silent when the caster has only the base form and nothing ahead of them:
    a character with no thread on the gift would otherwise read a one-item
    "forms" list saying nothing the technique's own name did not already say.
    """
    forms = technique["forms"]
    unlocked = [f for f in forms if not f["is_locked"]]
    locked = [f for f in forms if f["is_locked"]]
    perks = technique["perks"]

    lines: list[str] = []
    if len(unlocked) > 1 or locked:
        lines.append("      Forms you can work:")
        for form in unlocked:
            lines.extend(_render_unlocked_form(form))
    next_perk = technique["next_perk"]
    if locked or next_perk:
        lines.append("      Not yet yours:")
        lines.extend(
            f"        {_form_label(form)}, at thread level {form['unlock_thread_level']}"
            for form in locked
        )
        if next_perk:
            lines.append(f"        {next_perk['name']}, at thread level {next_perk['min_level']}")
    for perk in perks:
        lines.extend(_render_perk(perk))
    price = technique["price"]
    if price:
        lines.extend(_render_price(price))
    return lines


def _render_price(price: TechniquePricePayload) -> list[str]:
    """The caster's price and its real cost (#4099): what each paid cast spends."""
    lines = [f"      Price: {price['name']}"]
    if price["consumes"]:
        consumed = ", ".join(f"{c['quantity']}x {c['name']}" for c in price["consumes"])
        lines.append(f"        Consumes: {consumed}")
    if price["inflicts"]:
        lines.append(f"        Inflicts: {price['inflicts']}")
    return lines


def _render_unlocked_form(form: TechniqueFormPayload) -> list[str]:
    """One workable form: label, its numbers, and (for variants) what it does."""
    marker = " |w(default)|n" if form["is_default"] else ""
    lines = [
        f"        {_form_label(form)}{marker}",
        f"          intensity {form['intensity']}, control {form['control']}",
    ]
    if form["variant_id"] is not None:
        lines.append(f"          {form['effect_summary']['summary']}")
    return lines


def _render_perk(perk: TechniquePerkPayload) -> list[str]:
    """One perk held on a technique's thread: staff name and description, and the player's
    own name and description when she wrote them."""
    delta = perk["intensity_delta"]
    sign = "+" if delta >= 0 else ""
    lines = [f"      Perk: {perk['name']}" + (f" ({sign}{delta} intensity)" if delta else "")]
    if perk["description"]:
        lines.append(f"        {perk['description']}")
    if perk["custom_name"]:
        lines.append(f"        Custom name: {perk['custom_name']}")
    if perk["custom_description"]:
        lines.append(f"        Custom description: {perk['custom_description']}")
    return lines


def _render_magic_section(command: SheetRequest) -> list[str]:
    """The magic section (#1446): the active character's spellbook/status view.

    Mirrors the web Magic tab — both faces read ``_build_magic``. The sheet describes; the
    scene does: this lists gifts, techniques, motif, and aura — casting/weaving stays with
    the in-scene commands (``cast``, ``thread weave``, ``ritual``).
    """
    from world.character_sheets.serializers import (  # noqa: PLC0415
        _build_magic,
        get_character_sheet_queryset,
    )

    viewer = _viewer_sheet(command)
    sheet = get_character_sheet_queryset().get(pk=viewer.pk)
    magic = _build_magic(sheet)
    if magic is None:
        return ["Nothing is known of your magic."]
    lines = ["|wYour spellbook:|n"]
    for gift in magic["gifts"]:
        lines.extend(_render_magic_gift(gift))
    lines.extend(_render_magic_motif(magic["motif"]))
    lines.extend(_render_magic_aura(magic["aura"]))
    lines.extend(_render_magic_resonances(magic["resonances"]))
    return lines


def _render_magic_gift(gift: GiftEntry) -> list[str]:
    """Render a gift and its techniques for the spellbook."""
    lines = [f"  |w{gift['name']}|n"]
    for technique in gift["techniques"]:
        if technique["name"] == technique["catalog_name"]:
            label = f"{technique['name']} (level {technique['level']})"
        else:
            label = f"{technique['name']} ({technique['catalog_name']}, level {technique['level']})"
        lines.append(f"    {label}")
        lines.append(f"      {technique['effect_summary']['summary']}")
        lines.extend(_render_technique_forms(technique))
    if gift["resonances"]:
        lines.append(f"    resonances: {', '.join(gift['resonances'])}")
    return lines


def _render_magic_motif(motif: MotifSection | None) -> list[str]:
    """Render an optional motif and its resonance details."""
    if not motif:
        return []
    resonances = ", ".join(entry["name"] for entry in motif["resonances"])
    lines = [f"  Motif: {motif['description'] or resonances}"]
    if motif["description"] and resonances:
        lines.append(f"    resonances: {resonances}")
    return lines


def _render_magic_aura(aura: AuraData | None) -> list[str]:
    """Render the aura glimpse when the character has one."""
    if aura and aura["glimpse_story"]:
        return [f"  Aura: {aura['glimpse_story']}"]
    return []


def _render_magic_resonances(resonances: list[ResonanceBalanceEntry]) -> list[str]:
    """Render resonance balances when present."""
    if not resonances:
        return []
    return [
        "  Resonance:",
        *(
            f"    {entry['name']}: {entry['balance']} (lifetime {entry['lifetime_earned']})"
            for entry in resonances
        ),
    ]


def _render_status_section(command: SheetRequest) -> list[str]:
    """The status section (#1446): condition, purse, and AP for the active character.

    Mirrors the web Status panel — health/stamina/anima render as WORDS (wound bands,
    fatigue zones, anima band) over the same vocabularies; coin and AP are currencies
    and show numbers. Self-only, read-only.
    """
    from world.action_points.models import ActionPointPool  # noqa: PLC0415
    from world.currency.constants import format_coppers  # noqa: PLC0415
    from world.currency.services import get_or_create_purse  # noqa: PLC0415
    from world.fatigue.services import get_full_status  # noqa: PLC0415
    from world.magic.constants import anima_band_for  # noqa: PLC0415
    from world.vitals.services import derive_status_for_a_page  # noqa: PLC0415

    viewer = _viewer_sheet(command)
    character = viewer.character

    lines = [f"|wStatus — {character.key}:|n"]

    vitals = viewer.vitals_or_none
    wound = vitals.wound_description if vitals else "a healthy appearance"
    lines.append(
        f"  Condition: {derive_status_for_a_page(viewer, source='sheet/status')} — {wound}"
    )

    fatigue_pool = viewer.fatigue_or_none
    fatigue = get_full_status(viewer, pool=fatigue_pool)
    zones = ", ".join(
        f"{category}: {data['zone']}"
        for category, data in fatigue.items()
        if isinstance(data, dict)
    )
    lines.append(f"  Fatigue: {zones}")

    anima = character.anima_or_none
    if anima is not None:
        lines.append(f"  Anima: {anima_band_for(anima.current, anima.maximum)}")

    purse = get_or_create_purse(viewer)
    lines.append(f"  Coin: {format_coppers(purse.balance)}")

    pool = ActionPointPool.get_or_create_for_character(character)
    if pool is not None:
        banked = f" (+{pool.banked} banked)" if pool.banked else ""
        lines.append(f"  AP: {pool.current} of {pool.get_effective_maximum()} this week{banked}")
    return lines


def _parent_line(edge: ParentageEdgeType) -> str:
    from world.roster.constants import ParentageKind  # noqa: PLC0415

    label = "Foster parent" if edge.kind == ParentageKind.FOSTER else "Parent"
    plain = (ParentageKind.BIOLOGICAL, ParentageKind.FOSTER)
    qualifier = "" if edge.kind in plain else f" ({edge.kind})"
    return f"  {label}: {edge.parent.display_name}{qualifier}"


def _render_family_section(command: SheetRequest) -> list[str]:
    """``sheet/family`` (#2062) — the viewer's own visible kin, walked live.

    Shows what THIS character knows: the public record plus hidden truths
    they've learned. Blood, marriage, foster, and step relations are labeled
    distinctly (the Arx 1 in-law ambiguity is gone by construction).
    """
    character = command.caller
    sheet = character.character_sheet
    if sheet is None:
        return ["No character sheet."]
    from world.roster.models import Kinsperson, RosterEntry  # noqa: PLC0415
    from world.roster.services.kinship import (  # noqa: PLC0415
        children_of,
        incarnation_chain_of,
        parents_of,
        siblings_of,
        spouse_faces_of,
        spouses_of,
        step_parents_of,
    )

    node = Kinsperson.objects.filter(sheet=sheet).first()
    if node is None:
        return ["  No recorded kin."]
    try:
        viewer = sheet.roster_entry
    except RosterEntry.DoesNotExist:
        viewer = None

    lines: list[str] = ["|wFamily|n"]
    if node.family is not None:
        lines.append(f"  House: {node.family.name}")
    parent_edges = parents_of(node, viewer, include_foster=True)
    if parent_edges:
        lines.extend(_parent_line(edge) for edge in parent_edges)
    else:
        lines.append("  Parents: unknown")
    sibling_labels = siblings_of(node, viewer)
    if sibling_labels:
        people = {p.pk: p for p in Kinsperson.objects.filter(pk__in=sibling_labels)}
        for pk, label in sibling_labels.items():
            lines.append(f"  {label.replace('-', ' ').title()}: {people[pk].display_name}")
    from world.roster.constants import ParentageKind  # noqa: PLC0415

    spouses = [s.display_name for s in spouses_of(node, viewer)]
    spouses.extend(spouse_faces_of(node, viewer))
    lines.extend(f"  Spouse: {name}" for name in spouses)
    lines.extend(f"  Step-parent: {s.display_name}" for s in step_parents_of(node, viewer))
    foster_kind = ParentageKind.FOSTER
    lines.extend(
        f"  {'Foster child' if e.kind == foster_kind else 'Child'}: {e.child.display_name}"
        for e in children_of(node, viewer, include_foster=True)
    )
    lines.extend(
        f"  Past life: {i.kinsperson.display_name}" for i in incarnation_chain_of(node, viewer)
    )
    if len(lines) == 1:
        lines.append("  No recorded kin.")
    return lines


# Switch name → renderer. Add a section by writing a renderer and registering it here (and in
# SECTION_NAMES for the overview footer). Aliases (secret/secrets) map to the same renderer.


def _render_house_section(command: SheetRequest) -> list[str]:
    """``sheet/house`` (#1884) — the character's house: fealty, titles, tidings."""
    character = command.caller
    sheet = character.character_sheet
    if sheet is None:
        return ["No character sheet."]
    from world.roster.models import Kinsperson  # noqa: PLC0415
    from world.societies.houses.services import (  # noqa: PLC0415
        full_display_name,
        house_for_family,
        liege_chain_of,
    )
    from world.tidings.services import house_feed_for  # noqa: PLC0415

    node = Kinsperson.objects.filter(sheet=sheet).select_related("family").first()
    house = house_for_family(node.family) if node is not None else None
    if node is None or house is None:
        return ["  No house."]
    lines: list[str] = [f"|wHouse|n {house.name}", f"  Name: {full_display_name(node)}"]
    if house.words:
        lines.append(f'  Words: "{house.words}"')
    if house.colors:
        lines.append(f"  Colors: {house.colors}")
    lines.extend(
        f"  {facet.definition.name}: {facet.option.name}"
        for facet in house.facets.select_related("definition", "option")
    )
    lines.extend(
        f"  [{stamped.feature.name}] {stamped.feature.description}"
        for stamped in house.features.select_related("feature")
    )
    chain = liege_chain_of(house)
    if chain:
        lines.append("  Fealty: " + " -> ".join(liege.name for liege in chain))
    titles = list(node.titles_held.all())
    if titles:
        lines.append("  Titles: " + ", ".join(title.name for title in titles))
    feed = house_feed_for(house, limit=5)
    if feed:
        lines.append("  |wTidings|n")
        lines.extend(f"    {item.subject}: {item.headline}" for item in feed)
    return lines


def _identity_revealed_to(
    command: SheetRequest, viewer: CharacterSheet, target: CharacterSheet, face: Persona | None
) -> bool:
    """Whether the viewing character may see who is behind the face asked about.

    That is ``face`` when the name found only a face, else the face ``target`` presents.

    The rule is ``identity_revealed_to_viewer``, the one ``look`` and the web sheet
    read: the viewer's own character, staff, the primary face and a mask the viewer has
    seen through reveal; an unseen mask and a named alternate identity do not.
    """
    from world.scenes.models import Persona  # noqa: PLC0415
    from world.scenes.persona_display import identity_revealed_to_viewer  # noqa: PLC0415

    try:
        presented = face or active_persona_for_sheet(target)
    except Persona.DoesNotExist:
        # A sheet with no face at all has no mask to keep, as ``look`` reads it.
        return True
    account = command.account
    return identity_revealed_to_viewer(
        presented,
        viewer_sheet=viewer,
        is_staff=bool(account.is_staff) if account is not None else False,
    )


def _render_known_section(command: SheetRequest) -> list[str]:
    """``sheet/known [character]`` (#5381): the likes, struggles and goals a character is
    known for, as someone who is neither their player nor staff reads them.

    Mirrors the web sheet's "Known for" list through the same read
    (``character_sheets.serializers.known_for``): a well known entry is everyone's, a
    rumor shows only when the viewing character has learned its secret, and a private
    entry never shows. The name of a mask or alternate face the viewer has not seen through
    lists nothing, so the list never says whose face it is; an empty list reads the same
    whatever the reason. The character's real name lists what their roster page does,
    whatever they wear (#5403, ADR-5403-F). With no character it reads the viewer's own, as
    a stranger who has learned nothing would; a player reads every entry of their own on
    bare ``sheet``.
    """
    from world.character_sheets.serializers import known_for  # noqa: PLC0415
    from world.quirks.constants import EntryKind  # noqa: PLC0415
    from world.secrets.constants import PublicReach  # noqa: PLC0415

    viewer = _viewer_sheet(command)
    arg = (command.args or "").strip()
    target, face = _resolve_target(command, arg) if arg else (viewer, None)
    if target is None:
        return []
    lines = ["|wKnown for|n"]
    rows = known_for(
        target,
        viewer_sheet=lambda: viewer,
        identity_revealed=_identity_revealed_to(command, viewer, target, face),
    )
    for row in rows:
        rumor = f" ({PublicReach.RUMOR.label})" if row["public_reach"] == PublicReach.RUMOR else ""
        kind = EntryKind(row["entry_kind"]).names.singular
        lines.append(f"  {kind}: {row['name']}{rumor}")
        if row["description"]:
            lines.append(f"      {row['description']}")
    if len(lines) == 1:
        lines.append("  Nothing you know of.")
    return lines


def _render_homes_section(command: SheetRequest) -> list[str]:
    """``sheet/homes [character]`` (#5819): the houses a character owns and the bedrooms they
    hold, under their primary persona.

    The name of a mask or alternate face the viewer has not seen through lists nothing,
    so the list never says whose face it is.
    """
    from world.apartments.services import homes_of  # noqa: PLC0415

    viewer = _viewer_sheet(command)
    arg = (command.args or "").strip()
    target, face = _resolve_target(command, arg) if arg else (viewer, None)
    if target is None:
        return []
    if not _identity_revealed_to(command, viewer, target, face):
        return ["|wHomes|n", "  Nothing you know of."]
    owner = target.primary_persona
    lines = [f"|w{owner.name}'s Homes|n"]
    lines.extend(
        f"  {home.name}" + (f" ({home.where})" if home.where else "") for home in homes_of(owner)
    )
    if len(lines) == 1:
        lines.append("  None.")
    return lines


def _render_request_section(command: SheetRequest) -> list[str]:
    """``sheet/request``: submit, cancel, approve or deny sheet-update requests (#2628)."""
    from commands.sheet_request import SheetRequestDesk  # noqa: PLC0415

    character = _viewer_sheet(command).character
    return SheetRequestDesk(character, command.args or "").run()


SHEET_SECTIONS: dict[str, Callable[..., list[str]]] = {
    "known": _render_known_section,
    "secret": _render_secret_section,
    "secrets": _render_secret_section,
    "renown": _render_renown_section,
    "relationship": _render_relationships_section,
    "relationships": _render_relationships_section,
    "standing": _render_standing_section,
    "standings": _render_standing_section,
    "covenant": _render_covenant_section,
    "title": _render_titles_section,
    "titles": _render_titles_section,
    "crime": _render_crime_section,
    "crimes": _render_crime_section,
    "distinction": _render_distinction_section,
    "distinctions": _render_distinction_section,
    "magic": _render_magic_section,
    "family": _render_family_section,
    "kin": _render_family_section,
    "house": _render_house_section,
    "status": _render_status_section,
    "request": _render_request_section,
    "homes": _render_homes_section,
}

# Canonical section names shown in the bare-``sheet`` footer (deduped; one per real section).
SECTION_NAMES: tuple[str, ...] = (
    "known",
    "secret",
    "renown",
    "relationship",
    "standing",
    "covenant",
    "title",
    "crime",
    "distinction",
    "magic",
    "family",
    "house",
    "status",
    "request",
    "homes",
)
