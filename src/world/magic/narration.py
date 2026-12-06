"""Shared narration helpers for magic outcomes.

Public functions here are consumed by both the combat narration pipeline and the
standalone scene-cast narration path.  Keep this module free of Django model
imports so it can be called from any service layer without triggering ORM setup.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from world.magic.types.power_ledger import PowerLedger


def render_cast_outcome_narration(  # noqa: PLR0913 - stable caller signature
    *,
    actor_label: str,
    technique_name: str,
    target_label: str | None,
    outcome_label: str,
    success_level: int,  # noqa: ARG001  (reserved for future verb tuning)
    power_ledger: PowerLedger | None = None,
    fizzle_note: str | None = None,
    signature_snippet: str | None = None,
    price_snippet: str | None = None,
) -> str:
    """One-line deterministic narration for a standalone scene cast. Pure.

    ``price_snippet`` (#4099), when supplied, appends the caster's chosen price's
    cosmetic "— <snippet>" clause after the signature clause.
    """
    clause = power_outcome_clause(power_ledger)
    sig = signature_clause(signature_snippet)
    price = signature_clause(price_snippet)  # the same cosmetic "(em dash) <line>" clause shape
    target_part = f" at {target_label}" if target_label else ""
    head = f"{actor_label} casts {technique_name}{target_part}: {outcome_label}"
    suffix_parts = [c for c in (clause, sig, price) if c]
    base = f"{head} {' '.join(suffix_parts)}." if suffix_parts else f"{head}."
    return f"{base} {fizzle_note}" if fizzle_note else base


def render_unattributed_cast_narration(target_label: str | None) -> str:
    """What a concealed scene cast looked like to someone who cannot attribute it (#2734).

    The scene-path sibling of ``render_unattributed_action_narration``. Concealment
    hides attribution, not the event — an observer who fails detection still sees
    something take hold, they just cannot say who worked it or what it was.

    Carries no caster, no technique name and no outcome label: the outcome label is
    check vocabulary that only makes sense once you know a check was rolled, which is
    exactly the knowledge this tier lacks.

    Returns ``""`` for a target-less cast; callers must skip emitting on empty.
    """
    if not target_label:
        return ""
    return f"Something takes hold of {target_label}."


def render_vague_cast_narration(effect_line: str = "") -> str:
    """The line a marginally-detecting observer gets for a concealed cast (#2710/#2734).

    This tier knows a *working* happened — the thing the effect-only tier below it
    cannot tell — but still cannot name the caster or the technique. When the cast had
    a perceptible effect, that effect is folded in so this observer is never told
    strictly less than someone who rolled worse; with nothing to see, it degrades to
    the bare sensing line.

    Naming either party here would collapse this tier into the full one.
    """
    if effect_line:
        return f"{effect_line.rstrip('.')} — a working, though you cannot tell by whom."
    return "Something is being worked here — you cannot tell by whom."


def signature_clause(snippet: str | None) -> str:
    """Build a cosmetic em-dash clause from an already-resolved signature snippet.

    Returns ``""`` when ``snippet`` is falsy. The snippet is pre-resolved by the
    caller (``create_cast_outcome_pose``) so this function stays pure / ORM-free.

    Examples::

        signature_clause("spectral webs shimmer")
        # → "— spectral webs shimmer"

        signature_clause("")   # → ""
        signature_clause(None) # → ""
    """
    if not snippet:
        return ""
    return f"— {snippet}"


def power_outcome_clause(power_ledger: PowerLedger | None) -> str:
    """Return a short, dramatic prose clause describing the ledger's notable event.

    Inspects the ENVIRONMENT stage: an ENVIRONMENT ADD with a positive amount reads as a
    resonant node swelling the working's power. (A ward no longer contests a working's power,
    so no ward clause exists: #5424.)

    Returns ``""`` when it does not apply (plain unwarded, non-magic, or combo path).
    """
    if power_ledger is None:
        return ""

    return _environment_clause(power_ledger)


def _environment_clause(power_ledger: PowerLedger) -> str:
    """Return the place's-resonance clause (its ENVIRONMENT line, positive), or ``""``.

    Only the place's resonance line (#639) reads this way; a gift's substance line (#5018)
    shares the stage but is the room's reading, not the place's resonance.
    """
    from world.magic.constants import (  # noqa: PLC0415
        RESONANCE_ENVIRONMENT_LEDGER_LABEL,
        LedgerOp,
        PowerStage,
    )

    for entry in power_ledger.entries:
        if (
            entry.stage == PowerStage.ENVIRONMENT
            and entry.source_label == RESONANCE_ENVIRONMENT_LEDGER_LABEL
            and entry.op == LedgerOp.ADD
            and entry.amount > 0
        ):
            return "— the place's resonance swells the working"
    return ""


#: Placeholders every authored outcome line must carry (#3554). Substituted by literal
#: replacement, never ``str.format``, so a stray brace in staff prose cannot raise.
OUTCOME_NARRATION_PLACEHOLDERS: tuple[str, ...] = ("{actor}", "{target}")


def fill_narration_placeholders(text: str, *, actor: str, target: str) -> str:
    """Substitute ``{actor}`` and ``{target}`` in an authored outcome line. Pure.

    Only those two literal substrings are replaced; anything else in braces is left
    alone (the same rule as ``EscalationCurve.surge_narration``).
    """
    return text.replace("{actor}", actor).replace("{target}", target)


def validate_outcome_narration(value: str, field_name: str) -> None:
    """Reject a non-blank authored outcome line that omits ``{actor}`` or ``{target}``.

    An OUTCOME line is the fair record of who did what to whom, so both names must
    appear. Blank is always valid: it means "use the default sentence".
    """
    from django.core.exceptions import ValidationError  # noqa: PLC0415

    if not value:
        return
    missing = [p for p in OUTCOME_NARRATION_PLACEHOLDERS if p not in value]
    if missing:
        msg = f"Must contain {' and '.join(missing)} so the line names both parties."
        raise ValidationError({field_name: msg})
