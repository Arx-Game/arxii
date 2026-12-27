"""Fuzz: what can become of an agent, and what a character starts with (#5697).

The rules, from ADR-0092, ADR-0133 and the docstrings of ``world.assets.services``:

    "Only ``COMPROMISED`` is recoverable (back to ``ACTIVE``). ``LOST`` and ``DISMISSED``
        are terminal." "A no-op transition (same status -> same status) is allowed."
    Death: "finds active assets whose underlying Character died and transitions them to
        ``LOST``", for every co-owner.
    Introductions: "The introducer must own an ACTIVE NPCAsset for this NPC. The ally's
        character must be co-present in the introducer's room. The ally must not already
        co-own this asset."
    Pressing an NPC into service: "Raises ``CoercionError`` if the coercer holds no leverage
        over the target, or the target is already under coercion (... voluntary co-ownership
        via #2295 does not block coercion)", and ``CharmError`` "if the target is not charmed
        by the charmer, or the target is already under a charm-acquired asset".
    A distinction's starting asset: for every grant authored on it, one asset with the
        grant's role and name, and a standing "with the authored starting affection". Called
        again it changes nothing.
    A clue draw: "a weighted random clue from the pool, excluding held clues", and "None if
        the character holds every clue in the pool".

ADR-0092 does not say whether a compromised agent can be dismissed (the code refuses it),
so that one pair is left out.
"""

from __future__ import annotations

from contextlib import nullcontext
from itertools import product

from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import RoomFactory
from world.assets.constants import AssetAcquisitionSource, AssetRoleContext, AssetStatus
from world.assets.factories import (
    CluePoolEntryFactory,
    CluePoolFactory,
    DistinctionAssetGrantFactory,
    NPCAssetFactory,
)
from world.assets.models import NPCAsset
from world.assets.services import (
    CharmError,
    CoercionError,
    IllegalAssetTransitionError,
    IntroductionError,
    charm_into_asset,
    coerce_into_asset,
    draw_clue_from_pool,
    introduce_asset,
    reconcile_distinction_asset_grants,
    transition_asset_status,
    transition_assets_for_dead_character,
)
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.clues.models import CharacterClue
from world.conditions.constants import Allegiance
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.services import apply_condition
from world.distinctions.factories import CharacterDistinctionFactory, DistinctionFactory
from world.npc_services.models import NPCStanding
from world.roster.factories import RosterEntryFactory
from world.scenes.factories import PersonaFactory
from world.secrets.factories import LeverageFactory, SecretFactory

ACTIVE, COMPROMISED = AssetStatus.ACTIVE, AssetStatus.COMPROMISED
LOST, DISMISSED = AssetStatus.LOST, AssetStatus.DISMISSED
THERE, ELSEWHERE, NOWHERE = "there", "elsewhere", "both nowhere"
grants = st.dictionaries(
    st.sampled_from(AssetRoleContext.values),
    st.tuples(st.integers(-50, 50), st.sampled_from(["Old Friends", "A courier"])),
    max_size=3,
)


class WhatBecomesOfAnAgent(HypothesisTestCase):
    def test_the_lost_and_the_dismissed_never_come_back(self) -> None:
        """Every pair of statuses but the one ADR-0092 leaves open is listed."""
        may_become = {
            ACTIVE: (ACTIVE, COMPROMISED, LOST, DISMISSED),
            COMPROMISED: (COMPROMISED, ACTIVE, LOST),
            LOST: (LOST,),
            DISMISSED: (DISMISSED,),
        }
        for before, after in product(may_become, may_become):
            if (before, after) == (COMPROMISED, DISMISSED):
                continue
            with self.subTest(before=before, after=after):
                asset = NPCAssetFactory(status=before)
                allowed = after in may_become[before]
                with nullcontext() if allowed else self.assertRaises(IllegalAssetTransitionError):
                    transition_asset_status(asset, after)
                now = NPCAsset.objects.values_list("status", flat=True).get(pk=asset.pk)
                assert now == (after if allowed else before)

    @settings(max_examples=25)
    @given(claims=st.lists(st.sampled_from(AssetStatus.values), max_size=4))
    @example([])
    @example([ACTIVE, ACTIVE, COMPROMISED, DISMISSED])
    @example([LOST])
    def test_a_death_ends_every_active_claim_and_no_other(self, claims: list[str]) -> None:
        flush_cache()
        dead, living = PersonaFactory(), PersonaFactory()
        held = [NPCAssetFactory(asset_persona=dead, status=status) for status in claims]
        elsewhere = NPCAssetFactory(asset_persona=living)

        transition_assets_for_dead_character(dead.character_sheet.character)

        now = dict(NPCAsset.objects.values_list("pk", "status"))
        assert [now[asset.pk] for asset in held] == [
            LOST if status == ACTIVE else status for status in claims
        ]
        assert now[elsewhere.pk] == ACTIVE


class WhoMayBeIntroduced(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        hers=st.booleans(),
        status=st.sampled_from(AssetStatus.values),
        ally_is=st.sampled_from([THERE, ELSEWHERE, NOWHERE]),
        has_one=st.booleans(),
    )
    @example(hers=True, status=ACTIVE, ally_is=THERE, has_one=False)
    @example(hers=False, status=ACTIVE, ally_is=THERE, has_one=False)
    @example(hers=True, status=COMPROMISED, ally_is=THERE, has_one=False)
    @example(hers=True, status=ACTIVE, ally_is=ELSEWHERE, has_one=False)
    @example(hers=True, status=ACTIVE, ally_is=NOWHERE, has_one=False)
    @example(hers=True, status=ACTIVE, ally_is=THERE, has_one=True)
    def test_her_own_active_agent_meets_an_ally_who_is_there(
        self, hers: bool, status: str, ally_is: str, has_one: bool
    ) -> None:
        flush_cache()
        owner, ally = PersonaFactory(), PersonaFactory()
        # Two characters who are in no room at all are not in the same one.
        room = None if ally_is == NOWHERE else RoomFactory()
        owner.character_sheet.character.location = room
        ally.character_sheet.character.location = RoomFactory() if ally_is == ELSEWHERE else room
        agent = NPCAssetFactory(promoter_persona=owner if hers else PersonaFactory(), status=status)
        if has_one:
            NPCAssetFactory(promoter_persona=ally, asset_persona=agent.asset_persona)

        met = hers and status == ACTIVE and ally_is == THERE and not has_one
        if met:
            introduce_asset(introducer_persona=owner, ally_persona=ally, asset=agent)
        else:
            with self.assertRaises(IntroductionError):
                introduce_asset(introducer_persona=owner, ally_persona=ally, asset=agent)
        assert NPCAsset.objects.filter(promoter_persona=ally).count() == int(met or has_one)


class WhoMayBePressedIntoService(HypothesisTestCase):
    @settings(max_examples=25)
    @given(
        by_charm=st.booleans(),
        hold=st.sampled_from(["hers", "another's", "nobody's"]),
        claimed=st.sampled_from([None, *AssetAcquisitionSource.values]),
    )
    @example(by_charm=False, hold="hers", claimed=None)
    @example(by_charm=False, hold="hers", claimed=AssetAcquisitionSource.COERCION)
    @example(by_charm=False, hold="another's", claimed=None)
    @example(by_charm=False, hold="nobody's", claimed=None)
    @example(by_charm=False, hold="hers", claimed=AssetAcquisitionSource.PROMOTION)
    @example(by_charm=True, hold="hers", claimed=None)
    @example(by_charm=True, hold="hers", claimed=AssetAcquisitionSource.CHARM)
    @example(by_charm=True, hold="another's", claimed=None)
    @example(by_charm=True, hold="nobody's", claimed=None)
    def test_her_own_hold_makes_the_first_claim_of_its_kind(
        self, by_charm: bool, hold: str, claimed: str | None
    ) -> None:
        flush_cache()
        presser, other, target = PersonaFactory(), PersonaFactory(), PersonaFactory()
        holder = {"hers": presser, "another's": other}.get(hold)
        if holder is not None and by_charm:
            apply_condition(
                target.character_sheet.character,
                ConditionTemplateFactory(
                    sets_allegiance=Allegiance.ALLY_OF_CASTER,
                    allegiance_break_check_type=CheckTypeFactory(),
                ),
                source_character=holder.character_sheet.character,
            )
        elif holder is not None:
            LeverageFactory(
                holder_sheet=holder.character_sheet,
                subject_sheet=target.character_sheet,
                founded_on=SecretFactory(
                    subject_sheet=target.character_sheet, subject_persona=target
                ),
            )
        if claimed is not None:
            NPCAssetFactory(asset_persona=target, acquisition_source=claimed)

        source = AssetAcquisitionSource.CHARM if by_charm else AssetAcquisitionSource.COERCION
        taken = hold == "hers" and claimed != source
        press = {"target_persona": target, "role_context": AssetRoleContext.CONTACT}
        with nullcontext() if taken else self.assertRaises((CharmError, CoercionError)):
            if by_charm:
                charm_into_asset(charmer_persona=presser, **press)
            else:
                coerce_into_asset(coercer_persona=presser, **press)
        made = NPCAsset.objects.filter(promoter_persona=presser)
        assert [(row.asset_persona_id, row.acquisition_source) for row in made] == (
            [(target.pk, source)] if taken else []
        )


class WhatACharacterStartsWith(HypothesisTestCase):
    @settings(max_examples=25, deadline=None)
    @given(grants=grants)
    @example({})
    @example({AssetRoleContext.INFORMANT: (15, "Old Friends")})
    def test_each_grant_gives_one_agent_with_its_affection_once(
        self, grants: dict[str, tuple[int, str]]
    ) -> None:
        flush_cache()
        distinction = DistinctionFactory()
        for role_context, (affection, name) in grants.items():
            DistinctionAssetGrantFactory(
                distinction=distinction,
                role_context=role_context,
                starting_affection=affection,
                asset_display_name=name,
            )
        DistinctionAssetGrantFactory()  # another distinction's, never hers
        sheet = CharacterSheetFactory()
        held = CharacterDistinctionFactory(character=sheet, distinction=distinction)

        reconcile_distinction_asset_grants(held)
        reconcile_distinction_asset_grants(held)

        assets = NPCAsset.objects.filter(promoter_persona=sheet.primary_persona)
        assert sorted(
            (asset.role_context, asset.asset_persona.name, asset.acquisition_source)
            for asset in assets
        ) == sorted(
            (role_context, name, AssetAcquisitionSource.DISTINCTION_GRANT)
            for role_context, (_affection, name) in grants.items()
        )
        for asset in assets:
            assert asset.source_functionary_id is None
            standing = NPCStanding.objects.get(
                persona=sheet.primary_persona, npc_persona=asset.asset_persona
            )
            assert standing.affection == grants[asset.role_context][0]


class WhatAnAgentHears(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        weights=st.lists(st.integers(1, 5), min_size=1, max_size=4),
        held=st.sets(st.integers(0, 3)),
    )
    @example(weights=[1, 1, 1], held={0})
    @example(weights=[1, 1, 1], held={0, 1, 2})
    def test_only_a_clue_she_does_not_hold_is_drawn(
        self, weights: list[int], held: set[int]
    ) -> None:
        flush_cache()
        entry = RosterEntryFactory()
        pool = CluePoolFactory()
        clues = [CluePoolEntryFactory(pool=pool, weight=weight).clue for weight in weights]
        for index in held:
            if index < len(clues):
                CharacterClue.objects.create(roster_entry=entry, clue=clues[index])
        unheld = [clue for index, clue in enumerate(clues) if index not in held]

        for _draw in range(4):
            drawn = draw_clue_from_pool(pool, entry)
            assert drawn in unheld if unheld else drawn is None
