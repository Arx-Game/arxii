"""Action registry — lookup actions by key or by target type."""

from __future__ import annotations

from typing import TYPE_CHECKING

from actions.base import Action
from actions.definitions.accusations import (
    DenounceFramerAction,
    FileCriminalAccusationAction,
    ListDenounceableFramesAction,
    ListRefutableAccusationsAction,
    RefuteAccusationAction,
    SmearAction,
    mint_accusation,
)
from actions.definitions.acts import ListActsAction
from actions.definitions.allegiance import SendAwayAction
from actions.definitions.almanach import (
    AlmanachAddGangAction,
    AlmanachAddHoldingAction,
    AlmanachAssignHolderAction,
    AlmanachAttachSheetAction,
    AlmanachBatchUnclaimedAction,
    AlmanachCharterFiefAction,
    AlmanachClaimWardAction,
    AlmanachCloseRegionalEventAction,
    AlmanachCorrectKinAction,
    AlmanachCreateFamilyAction,
    AlmanachCreateKinAction,
    AlmanachDeleteRungAction,
    AlmanachDescribeDemesneAction,
    AlmanachEditHouseAction,
    AlmanachEditKinAction,
    AlmanachEditPersonAction,
    AlmanachFoundOrganizationAction,
    AlmanachLayOutAction,
    AlmanachLinkKinAction,
    AlmanachMoveRungAction,
    AlmanachNameRungAction,
    AlmanachOpenCrewSlotAction,
    AlmanachOpenRegionalEventAction,
    AlmanachPlanEstateAction,
    AlmanachPlantRungAction,
    AlmanachPromoteKinAction,
    AlmanachPublishAction,
    AlmanachRecordClaimAction,
    AlmanachRemoveHoldingAction,
    AlmanachRenameHoldingAction,
    AlmanachSetAppableAction,
    AlmanachSetCapacityAction,
    AlmanachSetHolderAction,
    AlmanachSetPledgedLiegeAction,
    AlmanachSetStationAction,
    AlmanachSetStatusAction,
    AlmanachSiteHoldingAction,
    AlmanachSwearAction,
    AlmanachUncharterFiefAction,
    AlmanachVacateHolderAction,
    AlmanachWithdrawClaimAction,
)
from actions.definitions.alterations import ResolveAlterationAction, SetScarLookAction
from actions.definitions.anima_ritual import AttuneAnimaRitualAction, EndorseAnimaRitualAction
from actions.definitions.appetites import DrainAction, FeedAction
from actions.definitions.areas import DeclareElevationAction
from actions.definitions.assets import IntroduceAssetAction
from actions.definitions.atlas_map import (
    AtlasCarveFootprintAction,
    AtlasClearFootprintAction,
    AtlasCreateRegionMapAction,
    AtlasMoveSeatAction,
    AtlasPaintRiverAction,
    AtlasPaintTerrainAction,
    AtlasResetRiversAction,
    AtlasRestoreFootprintAction,
)
from actions.definitions.battles import (
    BattleStatusAction,
    BeginBattleRoundAction,
    BrowseBattleCatalogAction,
    ChallengeChampionDuelAction,
    ConcludeBattleAction,
    CreateBattleAction,
    DeclareBattleActionAction,
    EnlistBattleParticipantAction,
    JoinPlaceEncounterAction,
    ListPlaceEncountersAction,
    OpenPlaceEncounterAction,
    ResolveBattleRoundAction,
    SpawnBattleUnitsAction,
    StageBattleMapAction,
)
from actions.definitions.boards import (
    EditBoardPostAction,
    ListBoardAction,
    PostToBoardAction,
    ReadBoardPostAction,
    RemoveBoardPostAction,
)
from actions.definitions.captivity import DemandRansomAction
from actions.definitions.cast import CastTechniqueAction, ListCastableAction
from actions.definitions.ceremonies import (
    AbandonCeremonyAction,
    CeremonyOfferingAction,
    CeremonySpeechAction,
    FinishCeremonyAction,
    OpenBlessingAction,
    OpenCeremonyAction,
    OpenConversionAction,
    OpenCoronationAction,
    OpenFuneralAction,
    OpenRiteAction,
    OpenSermonAction,
    OpenWeddingAction,
    RespondConversionOfferAction,
    RespondSeanceOfferAction,
    RespondWeddingConsentOfferAction,
    ShowCeremonyAction,
)
from actions.definitions.channels import (
    BanChannelAuthorAction,
    DeleteChannelMessageAction,
    JoinChannelAction,
    LeaveChannelAction,
    PostToChannelAction,
    SetChannelIdentityAction,
    SetChannelMuteAction,
)
from actions.definitions.charm_asset import CharmAssetAction
from actions.definitions.coercion import coerce, reveal_secret
from actions.definitions.collect_food import CollectFoodAction
from actions.definitions.combat_maneuvers import (
    AwaitOpeningAction,
    ChargeAction,
    CoverAction,
    DemoralizeAction,
    DigDeepAction,
    DisengageAction,
    DodgePlanAction,
    EngageAction,
    FleeAction,
    InterposeAction,
    JoinEncounterAction,
    JoustAction,
    LeaveEncounterAction,
    MarkAction,
    ParleyAction,
    ReadyAction,
    RevertComboAction,
    StrikeAction,
    SuccorAction,
    UpgradeComboAction,
    UseItemManeuverAction,
)
from actions.definitions.combat_status import CombatCombosAction, CombatStatusAction
from actions.definitions.comfort import ComfortAction
from actions.definitions.communication import (
    EmitAction,
    MutterAction,
    OOCSayAction,
    PemitAction,
    PoseAction,
    SayAction,
    WhisperAction,
)
from actions.definitions.companions import (
    BindCompanionAction,
    CompanionEmoteAction,
    CompanionFightAction,
    DeployCompanionAction,
    DismountCompanionAction,
    MountCompanionAction,
    OrderCompanionAction,
    PromoteSummonAction,
    ReleaseCompanionAction,
)
from actions.definitions.conditions import (
    answer_condition_consent,
    break_free,
    rally,
    take_breath,
    treat_condition,
)
from actions.definitions.consent_preferences import (
    AddSocialConsentBlacklistAction,
    AddSocialConsentWhitelistAction,
    RemoveSocialConsentBlacklistAction,
    RemoveSocialConsentWhitelistAction,
    SetSocialConsentCategoryRuleAction,
    SetSocialConsentPreferenceAction,
)
from actions.definitions.covenants import (
    AssignCovenantRankAction,
    DepositCovenantFundsAction,
    DisengageCovenantMembershipAction,
    EngageCovenantMembershipAction,
    KickCovenantMemberAction,
    LeaveCovenantAction,
    StandDownBattleCovenantAction,
    TransferTopRankAction,
    WithdrawCovenantFundsAction,
)
from actions.definitions.crafting import (
    AttachFacetAction,
    AttachStyleAction,
    CraftQuoteAction,
    CreateItemAction,
    CutGemAction,
    DetachFacetAction,
)
from actions.definitions.crown import CallCrownVoteAction, CastCrownVoteAction
from actions.definitions.currency import DepositCoinsAction, GiveCoinsAction, WithdrawCoinsAction
from actions.definitions.deeds import SaveDeedStoryAction, SpreadTaleAction
from actions.definitions.details_box import EditDetailsBoxAction
from actions.definitions.distinctions import (
    GMAwardDistinctionAction,
    ReviewSheetUpdateRequestAction,
    SubmitSheetUpdateRequestAction,
)
from actions.definitions.divorce import InitiateDivorceAction
from actions.definitions.dodge_settings import DodgeSettingsAction
from actions.definitions.domains import (
    AddDomainHoldingAction,
    AppointDomainOfficeAction,
    AssignGarrisonAction,
    GrantMaterialAction,
    RelieveGarrisonAction,
    SetAskingPriceAction,
    StartDomainImprovementAction,
    TransferFoodAction,
    VacateDomainOfficeAction,
)
from actions.definitions.doors import BreakExitAction, LockAction, PickLockAction, UnlockAction
from actions.definitions.dramatic_moments import (
    ConfirmDramaticMomentSuggestionAction,
    DismissDramaticMomentSuggestionAction,
    DismissGMPromptAction,
)
from actions.definitions.dreams import (
    AscendAction,
    DescendAction,
    DreamwalkAction,
    SleepAction,
)
from actions.definitions.drift_correction import PerformSettlingRiteAction
from actions.definitions.duels import (
    AcceptChallengeAction,
    AcknowledgeRiskAction,
    ChallengeAction,
    DeclineChallengeAction,
    DuelStatusAction,
    ProposeLethalDuelAction,
    WithdrawChallengeAction,
    YieldAction,
)
from actions.definitions.endorsements import (
    AnswerPoseProposalAction,
    PoseEndorseAction,
    SceneEntryEndorseAction,
    StylePresentationEndorseAction,
    WithdrawPoseEndorsementAction,
)
from actions.definitions.estates import WillReadingAction
from actions.definitions.events import (
    CancelEventAction,
    CaterEventAction,
    CompleteEventAction,
    ContributeGrandeurAction,
    CreateEventAction,
    InviteToEventAction,
    RespondInvitationAction,
    ScheduleEventAction,
    StartEventAction,
)
from actions.definitions.evidence import (
    DisposeEvidenceAction,
    ExamineEvidenceAction,
    GatherEvidenceAction,
    ListFrameEvidenceAction,
    ProduceCaseEvidenceAction,
    StartFrameJobAction,
)
from actions.definitions.fashion import (
    CoverUpAction,
    JudgePresentationAction,
    PresentOutfitAction,
    RevealAction,
    ShowcaseAction,
)
from actions.definitions.fatigue import RestAction
from actions.definitions.forms import RevertFormAction, ShiftFormAction
from actions.definitions.gift_acquisition import (
    AcceptTechniqueOfferAction,
    AcceptThreadWeavingOfferAction,
    PurchaseGiftUnlockAction,
)
from actions.definitions.gift_substance import ConjureSubstanceAction
from actions.definitions.gm_adjudication import (
    GMApplyConditionAction,
    GMAwardAction,
    GMListConditionsAction,
    GMRemoveConditionAction,
    InvokeCatalogCheckAction,
    SummonPlayerAction,
)
from actions.definitions.gm_catalog import FindSituationAction, SubmitCatalogSuggestionAction
from actions.definitions.gm_combat import (
    AddEncounterParticipantAction,
    AddOpponentAction,
    BeginEncounterRoundAction,
    CreateEncounterAction,
    EndEncounterAction,
    GMTriggerDramaticBeatAction,
    PauseEncounterAction,
    PreviewOpponentDefaultsAction,
    RemoveEncounterParticipantAction,
    RemoveOpponentAction,
    ResolveEncounterRoundAction,
    SpawnCreatureAction,
    UpdateEncounterSettingsAction,
)
from actions.definitions.gm_npcs import MintStoryNPCAction
from actions.definitions.gm_props import (
    GMListKindlingAction,
    GMListSubstancesAction,
    KindleResonanceAction,
    MarkSubstancePresentAction,
    StagePropAction,
    StagePropertyAction,
)
from actions.definitions.gm_standoff import (
    GMOpenStandoffAction,
    GMStandoffConfirmAction,
    GMStandoffHoldAction,
    GMStandoffMoraleAction,
    GMStandoffOverrideAction,
)
from actions.definitions.gm_stories import (
    ClaimGroupStoryRequestAction,
    CompleteStoryAction,
    DeclareStakesAction,
    MarkBeatAction,
    PromoteEpisodeAction,
    RequestGMForCovenantAction,
    ResolveEpisodeAction,
    WithdrawGroupStoryRequestAction,
)
from actions.definitions.gm_story import (
    AdvanceClockAction,
    GMListRunnableBeatsAction,
    RunBeatAction,
)
from actions.definitions.gm_summon_offers import AcceptGMSummonAction, DeclineGMSummonAction
from actions.definitions.goals import (
    CompleteGoalAction,
    LogGoalProgressAction,
    SetCharacterGoalsAction,
)
from actions.definitions.gossip import (
    ListGossipAction,
    PlantGossipAction,
    SeekGossipAction,
    SuppressGossipAction,
)
from actions.definitions.hazards import HazardEndureAction, HazardRetreatAction
from actions.definitions.imbue import ImbueAction
from actions.definitions.investigation import SearchAction, StartInvestigationAction
from actions.definitions.items import (
    ActivatePermitAction,
    EquipAction,
    GrantItemAction,
    PutInAction,
    SetContainerPolicyAction,
    StealAction,
    TakeOutAction,
    UnequipAction,
    UseItemAction,
)
from actions.definitions.journals import (
    CreateJournalEntryAction,
    EditJournalEntryAction,
    RespondToJournalAction,
    SetJournalDispositionAction,
    SetRetortConsentAction,
)
from actions.definitions.keepsakes import DeclareKeepsakeAction, ReleaseKeepsakeAction
from actions.definitions.language import SetLanguageAction, TrainLanguageAction
from actions.definitions.locations import (
    AssignRoomTenantAction,
    CommissionDecorationAction,
    DigRoomAction,
    EndRoomTenancyAction,
    LinkRoomsAction,
    PlaceFixtureAction,
    PlaceRoomAction,
    PrepareBuildingAction,
    PurchaseBuildingAction,
    RefurbishBuildingAction,
    RemoveFixtureAction,
    RemoveRoomAction,
    RenameExitAction,
    ResizeRoomAction,
    RoomEditAction,
    SetBuildingStyleAction,
    SetPrimaryHomeAction,
    SettleBuildingArrearsAction,
    StartBuildingActivationAction,
    StartBuildingRenovationAction,
    StartExtensionAction,
    TagRoomResonanceAction,
    ToggleUltraUpkeepAction,
    UnlinkRoomsAction,
    UntagRoomResonanceAction,
)
from actions.definitions.manifest import ManifestSetAction
from actions.definitions.market import (
    BuyStockAction,
    BuyWareAction,
    FinishWareAction,
    ListWareAction,
    SellMaterialsAction,
    SellToFenceAction,
    ServiceCraftAction,
    SetServiceOfferAction,
)
from actions.definitions.missives import (
    AcceptMissiveAction,
    ReadMissiveAction,
    RefuseMissiveAction,
    ReplyMissiveAction,
    SendMissiveAction,
)
from actions.definitions.mood import SetMoodAction
from actions.definitions.motif_facet import BindMotifFacetAction, UnbindMotifFacetAction
from actions.definitions.motif_style import (
    BindMotifStyleAction,
    ListMotifStylesAction,
    UnbindMotifStyleAction,
)
from actions.definitions.movement import (
    DropAction,
    GetAction,
    GiveAction,
    HomeAction,
    StopTravelAction,
    TravelAction,
    TravelToPersonAction,
    TraverseExitAction,
)
from actions.definitions.npc_ambience import (
    ExpelCharacterAction,
    LiftExpulsionBarAction,
    ServantPrepareBathAction,
    ServantPrepareMealAction,
)
from actions.definitions.npc_assignments import (
    AssignDoormanAction,
    AssignGuardAction,
    AssignServantAction,
    ListDoormanAssignmentsAction,
    ListGuardAssignmentsAction,
    ListServantAssignmentsAction,
    UnassignDoormanAction,
    UnassignGuardAction,
    UnassignServantAction,
)
from actions.definitions.npc_cast import (
    DescribeCrowdAction,
    PlaceNPCInSceneAction,
    VoiceCrowdAction,
)
from actions.definitions.npc_lending import (
    AnswerNPCLoanAction,
    OfferNPCAction,
    RequestNPCBorrowAction,
    TakeBackNPCAction,
)
from actions.definitions.npc_services import (
    end_npc_interaction,
    resolve_npc_offer,
    start_npc_interaction,
)
from actions.definitions.org_appeals import (
    org_appeal_lodge_action,
    org_appeal_resolve_action,
    org_appeal_signon_action,
    org_appeal_withdraw_action,
)
from actions.definitions.org_vault import (
    deliver_collection,
    treasury_withdraw,
    vault_deposit,
    vault_withdraw,
)
from actions.definitions.organizations import (
    issue_proclamation_action,
    org_apply_action,
    org_demote_action,
    org_expel_action,
    org_invite_action,
    org_join_action,
    org_leave_action,
    org_promote_action,
)
from actions.definitions.outfits import (
    AddOutfitSlotAction,
    ApplyOutfitAction,
    DeleteOutfitAction,
    ListOutfitsAction,
    RemoveOutfitSlotAction,
    RenameOutfitAction,
    SaveOutfitAction,
    UndressAction,
)
from actions.definitions.pacts import RenouncePactAction
from actions.definitions.perception import (
    GlanceAction,
    InventoryAction,
    LookAction,
    LookAtItemAction,
)
from actions.definitions.personas import SetActivePersonaAction
from actions.definitions.places import JoinPlaceAction, LeavePlaceAction
from actions.definitions.portals import DissolvePortalAnchorAction, InstallPortalAnchorAction
from actions.definitions.positioning import (
    GMAttachFeatureAction,
    GMDetachFeatureAction,
    GMPlaceInPositionAction,
    LandAction,
    ListBlueprintsAction,
    ListPositionsAction,
    ListStagedPositionsAction,
    MoveToPositionAction,
    PassHeldGroundAction,
    PerformStuntAction,
    SetTheStageAction,
    StepToSquareAction,
    TakeFlightAction,
    TakePositionAction,
)
from actions.definitions.primum import HarvestPrimumAction
from actions.definitions.progression import (
    AnswerMentoringAction,
    ManageTrainingAction,
    PurchaseUnlockAction,
)
from actions.definitions.progression_rewards import (
    ClaimKudosAction,
    ClaimRandomSceneAction,
    ClearPathIntentAction,
    ConveneDuranceAction,
    DuranceStatusAction,
    KudosBalanceAction,
    ListNominationsAction,
    ListRandomSceneTargetsAction,
    NominateAction,
    RerollRandomSceneAction,
    SelectPathAction,
    SetPathIntentAction,
    WithdrawNominationAction,
)
from actions.definitions.projects import (
    CheckContributeAction,
    DonateToProjectAction,
    LaunchPropagandaCampaignAction,
    StoryContributeAction,
)
from actions.definitions.quirks import (
    AnnotateTaggedCheckAction,
    CreateQuirkAction,
    DeleteQuirkAction,
    UpdateQuirkAction,
)
from actions.definitions.relationships import (
    AdvanceLabelAwarenessAction,
    AdvanceRelationshipTierAction,
    DeclareLabelAction,
    EndLabelAction,
    RelationshipBumpAction,
    SetTieAllocationAction,
    SetTieSummaryAction,
    ShiftLabelAction,
)
from actions.definitions.ritual import PerformRitualAction
from actions.definitions.room_features import (
    FundRoomWardAction,
    RepairLabStationAction,
    StartDefenseInstallationAction,
    StartRoomFeatureProjectAction,
)
from actions.definitions.round_pull import PullForTheRoundAction
from actions.definitions.rounds import (
    EndRoundAction,
    ForceResolveRoundAction,
    InterposeSceneAction,
    JoinRoundAction,
    LeaveRoundAction,
    PassRoundAction,
    SetRoundModeAction,
    StartRoundAction,
    SuccorSceneAction,
)
from actions.definitions.sanctum import (
    SanctumAbsorbAction,
    SanctumDissolveAction,
    SanctumHomecomingAction,
    SanctumInstallAction,
    SanctumPurgingAction,
    SanctumSeverAction,
    SanctumWeaveAction,
)
from actions.definitions.scene_checks import (
    AnswerCheckCallAction,
    CallForCheckAction,
    DeclineCheckCallAction,
    ProposeCheckAction,
    SceneSelfCheckAction,
)
from actions.definitions.scene_reactions import (
    ReactToWindowAction,
    ToggleFavoriteAction,
    ToggleReactionAction,
)
from actions.definitions.scenes import (
    FinishSceneAction,
    GrantSceneGMAction,
    MarkDecisiveCheckAction,
    StartSceneAction,
    TruncatePrecaptureAction,
)
from actions.definitions.ships import (
    CommissionShipAction,
    RepairShipAction,
    ShipStatusAction,
    UpgradeShipAction,
)
from actions.definitions.sineating import (
    DeclineSineatingAction,
    EntreatSineatingAction,
    PerformSineatingAction,
)
from actions.definitions.situations import PlaceChallengeAction, SetSituationAction
from actions.definitions.social import (
    blackmail,
    boon,
    boon_charm,
    boon_con,
    boon_menace,
    deceive,
    entrance,
    flirt,
    intimidate,
    perform,
    persuade,
    resolve_entry_flourish,
    restore_sense,
    seduce,
    settle,
    taunt,
)
from actions.definitions.social_requests import (
    DeceiveRequestAction,
    DrainRequestAction,
    EntranceRequestAction,
    FeedRequestAction,
    FlirtRequestAction,
    IntimidateRequestAction,
    PerformRequestAction,
    PersuadeRequestAction,
    RestoreSenseRequestAction,
    SeduceRequestAction,
    SettleRequestAction,
    TauntRequestAction,
)
from actions.definitions.speaker_queue import (
    AdvanceSpeakerQueueAction,
    CloseSpeakerQueueAction,
    JoinSpeakerQueueAction,
    LeaveSpeakerQueueAction,
    OpenSpeakerQueueAction,
    SkipSpeakerAction,
)
from actions.definitions.species_gm import ApplyShadeUndeathAction
from actions.definitions.standing_declarations import declare_standing_action
from actions.definitions.standoff import (
    StandoffFightAction,
    StandoffPressAction,
    StandoffProfileAction,
    StandoffReadAction,
    StandoffShareAngleAction,
    StandoffTermsAction,
)
from actions.definitions.stealth import RevealToAction, SneakAction, UnsneakAction
from actions.definitions.story_builder import (
    CloseSceneRoomAction,
    CreateStoryAreaAction,
    EditStoryAreaAction,
    GrantStoryRoomAccessAction,
    JoinStoryRoomAction,
    LeaveStoryRoomAction,
    RemoveStoryAreaAction,
    RevokeStoryRoomAccessAction,
    SpinUpSceneRoomAction,
    StoryDigRoomAction,
    StoryEditRoomAction,
    StoryLinkRoomsAction,
    StoryPlaceRoomAction,
    StoryRemoveRoomAction,
    StoryUnlinkRoomsAction,
)
from actions.definitions.study import StudyAction, StudyItemAction
from actions.definitions.tasking import (
    AcceptOrgTaskAction,
    AssignTaskAgentAction,
    ClearRoomListenersAction,
    CollectHarvestAction,
    DetectListenersAction,
    FlipListenerAction,
    IssueOrgTaskAction,
    ListOrgTasksAction,
    PlantRedHerringAction,
    PostListenerAction,
    SuppressListenerAction,
)
from actions.definitions.tavern_games import (
    JoinGameAction,
    LeaveGameAction,
    OpenGameAction,
    RollGameAction,
)
from actions.definitions.technique_authoring import AuthorTechniqueAction
from actions.definitions.technique_training import TrainTechniqueAction
from actions.definitions.thread_perks import (
    BuyThreadPerkAction,
    RefundThreadPerkAction,
    RenameThreadPerkAction,
    ShowThreadPerkAction,
)
from actions.definitions.threads import WeaveThreadAction
from actions.definitions.trade import (
    AcceptTradeAction,
    CancelTradeAction,
    ConfirmTradeAction,
    ProposeTradeAction,
    SetTradeCoinAction,
    StageTradeItemAction,
    UnstageTradeItemAction,
)
from actions.definitions.traps import (
    ArmTrapAction,
    DisarmTrapAction,
    GmDisarmTrapAction,
    ListRoomTrapsAction,
)
from actions.definitions.turf import StartGangTurfAction
from actions.definitions.vault import (
    VaultAccessAddAction,
    VaultAccessListAction,
    VaultAccessRemoveAction,
)
from actions.definitions.vitals import (
    CarryBodyAction,
    GiveDeathKudosAction,
    RetireCharacterAction,
    SetDownBodyAction,
    WakeAction,
)
from actions.definitions.voyages import (
    AbandonVoyageAction,
    AdvanceLegAction,
    CompleteVoyageAction,
    DepartVoyageAction,
    InviteToVoyageAction,
    RespondVoyageInviteAction,
    StartVoyageAction,
)
from actions.definitions.windows import CloseWindowAction, OpenWindowAction
from actions.definitions.world_builder import (
    AuthorClueAction,
    CreateAreaAction,
    EditAreaAction,
    PromoteAreaAction,
    PromoteRoomAction,
    StaffAddAmbientConditionAction,
    StaffAddAmbientEmitAction,
    StaffAddAmbientLineAction,
    StaffAddPlaceAction,
    StaffAssignFunctionaryAction,
    StaffBatchDigAction,
    StaffDigRoomAction,
    StaffDuplicateRoomAction,
    StaffEditPlaceAction,
    StaffEditRoomAction,
    StaffInstallRoomFeatureAction,
    StaffLinkRoomsAction,
    StaffMoveRoomAction,
    StaffPlaceClueAction,
    StaffPlaceClueTriggerAction,
    StaffPlacePortalAnchorAction,
    StaffPlaceRoomAction,
    StaffPublishRoomAction,
    StaffRemoveAmbientConditionAction,
    StaffRemoveAmbientEmitAction,
    StaffRemoveAmbientLineAction,
    StaffRemoveAreaAction,
    StaffRemoveClueAction,
    StaffRemoveClueTriggerAction,
    StaffRemoveFunctionaryAction,
    StaffRemovePlaceAction,
    StaffRemovePortalAnchorAction,
    StaffRemoveRoomAction,
    StaffRemoveRoomDescVariantAction,
    StaffRemoveRoomFeatureAction,
    StaffRenameExitAction,
    StaffSetExitDetailAction,
    StaffSetRoomBlueprintAction,
    StaffSetRoomDescVariantAction,
    StaffSetRoomStatAction,
    StaffSetStartingRoomAction,
    StaffSetTravelHubAction,
    StaffUnlinkRoomsAction,
)
from actions.definitions.worship import (
    AnswerBeingPromptAction,
    ClosePledgeAction,
    DedicateTempleAction,
    DissolveShrineAction,
    FoundShrineAction,
    PerformWorshipRiteAction,
    PrayAction,
    RevokeTempleAction,
    SacrificeAction,
    SendVisionAction,
    TakePledgeAction,
)
from actions.types import TargetType

if TYPE_CHECKING:
    from actions.models import ActionTemplate

# All base action instances. Each is a singleton — actions are stateless.
_ALL_ACTIONS: list[Action] = [
    LookAction(),
    GlanceAction(),
    LookAtItemAction(),
    InventoryAction(),
    SearchAction(),
    # #5423 - study a person or a thing; replaced identify, sense_mood and reveal_condition.
    StudyAction(),
    StudyItemAction(),
    SayAction(),
    OOCSayAction(),
    PoseAction(),
    EmitAction(),
    WhisperAction(),
    MutterAction(),
    PemitAction(),
    GetAction(),
    DropAction(),
    GiveAction(),
    EquipAction(),
    UnequipAction(),
    RoomEditAction(),
    PurchaseBuildingAction(),
    DigRoomAction(),
    ResizeRoomAction(),
    RemoveRoomAction(),
    LinkRoomsAction(),
    UnlinkRoomsAction(),
    RenameExitAction(),
    PlaceRoomAction(),
    SetBuildingStyleAction(),
    PlaceFixtureAction(),
    RemoveFixtureAction(),
    AssignRoomTenantAction(),
    EndRoomTenancyAction(),
    SetPrimaryHomeAction(),
    TagRoomResonanceAction(),
    UntagRoomResonanceAction(),
    CommissionDecorationAction(),
    StartExtensionAction(),
    StartBuildingRenovationAction(),
    StartBuildingActivationAction(),
    SettleBuildingArrearsAction(),
    RefurbishBuildingAction(),
    PrepareBuildingAction(),
    ToggleUltraUpkeepAction(),
    DonateToProjectAction(),
    CheckContributeAction(),
    StoryContributeAction(),
    LaunchPropagandaCampaignAction(),
    SetActivePersonaAction(),
    EditDetailsBoxAction(),
    SneakAction(),
    RevealToAction(),
    UnsneakAction(),
    # #1866 — Places join/leave telnet coverage.
    JoinPlaceAction(),
    LeavePlaceAction(),
    ShiftFormAction(),
    RevertFormAction(),
    SetSocialConsentPreferenceAction(),
    SetSocialConsentCategoryRuleAction(),
    AddSocialConsentWhitelistAction(),
    RemoveSocialConsentWhitelistAction(),
    AddSocialConsentBlacklistAction(),
    RemoveSocialConsentBlacklistAction(),
    SpreadTaleAction(),
    SaveDeedStoryAction(),
    PutInAction(),
    TakeOutAction(),
    StealAction(),
    SetContainerPolicyAction(),
    WithdrawCoinsAction(),
    DepositCoinsAction(),
    GiveCoinsAction(),
    ProposeTradeAction(),
    AcceptTradeAction(),
    StageTradeItemAction(),
    UnstageTradeItemAction(),
    SetTradeCoinAction(),
    ConfirmTradeAction(),
    CancelTradeAction(),
    ActivatePermitAction(),
    UseItemAction(),
    GrantItemAction(),
    GMAwardDistinctionAction(),
    SubmitSheetUpdateRequestAction(),
    ReviewSheetUpdateRequestAction(),
    # #2183 — dramatic-moment suggestion confirm/dismiss (account-authorized GM inbox).
    ConfirmDramaticMomentSuggestionAction(),
    DismissDramaticMomentSuggestionAction(),
    # #4101 — the generalized GM prompt queue's dismiss (narration kinds).
    DismissGMPromptAction(),
    # #1866 — crafting telnet coverage.
    AttachFacetAction(),
    DetachFacetAction(),
    AttachStyleAction(),
    CreateItemAction(),
    # #3006 Task 3 — gem cutting is player-reachable.
    CraftQuoteAction(),
    CutGemAction(),
    ApplyOutfitAction(),
    UndressAction(),
    ListOutfitsAction(),
    # #1866 — outfit CRUD telnet coverage.
    SaveOutfitAction(),
    RenameOutfitAction(),
    DeleteOutfitAction(),
    AddOutfitSlotAction(),
    RemoveOutfitSlotAction(),
    PresentOutfitAction(),
    JudgePresentationAction(),
    ShowcaseAction(),
    RevealAction(),
    CoverUpAction(),
    PoseEndorseAction(),
    AnswerPoseProposalAction(),
    WithdrawPoseEndorsementAction(),
    SceneEntryEndorseAction(),
    StylePresentationEndorseAction(),
    TraverseExitAction(),
    TravelAction(),
    TravelToPersonAction(),
    StopTravelAction(),
    HomeAction(),
    MoveToPositionAction(),
    PassHeldGroundAction(),
    PerformStuntAction(),
    GMAttachFeatureAction(),
    GMDetachFeatureAction(),
    TakePositionAction(),
    StepToSquareAction(),
    TakeFlightAction(),
    LandAction(),
    GMPlaceInPositionAction(),
    SetTheStageAction(),
    ListPositionsAction(),
    ListStagedPositionsAction(),
    ListBlueprintsAction(),
    SetSituationAction(),
    PlaceChallengeAction(),
    PerformRitualAction(),
    PerformSettlingRiteAction(),
    EntreatSineatingAction(),
    PerformSineatingAction(),
    DeclineSineatingAction(),
    # #3292 - tavern games: coin-stakes dice gambling open/join/roll/leave.
    OpenGameAction(),
    JoinGameAction(),
    RollGameAction(),
    LeaveGameAction(),
    AuthorTechniqueAction(),
    TrainTechniqueAction(),
    SetLanguageAction(),
    TrainLanguageAction(),
    # #2994 — declared internal mood (read by a study for mood, #5423).
    SetMoodAction(),
    ImbueAction(),
    WeaveThreadAction(),
    # #4458 - buy, refund and rename a thread perk; #5403 - show it on a persona.
    BuyThreadPerkAction(),
    RefundThreadPerkAction(),
    RenameThreadPerkAction(),
    ShowThreadPerkAction(),
    StartRoundAction(),
    JoinRoundAction(),
    LeaveRoundAction(),
    EndRoundAction(),
    DisarmTrapAction(),
    ListRoomTrapsAction(),
    ArmTrapAction(),
    GmDisarmTrapAction(),
    PassRoundAction(),
    ForceResolveRoundAction(),
    SetRoundModeAction(),
    SuccorSceneAction(),
    InterposeSceneAction(),
    FleeAction(),
    CoverAction(),
    InterposeAction(),
    SuccorAction(),
    ChargeAction(),
    StrikeAction(),
    AwaitOpeningAction(),
    JoustAction(),
    UseItemManeuverAction(),
    EngageAction(),
    DisengageAction(),
    DigDeepAction(),
    DemoralizeAction(),
    ParleyAction(),
    MarkAction(),
    DodgePlanAction(),
    DodgeSettingsAction(),
    PullForTheRoundAction(),
    StandoffReadAction(),
    StandoffPressAction(),
    StandoffTermsAction(),
    StandoffFightAction(),
    StandoffShareAngleAction(),
    StandoffProfileAction(),
    GMStandoffConfirmAction(),
    GMStandoffHoldAction(),
    GMStandoffOverrideAction(),
    GMStandoffMoraleAction(),
    GMOpenStandoffAction(),
    ReadyAction(),
    UpgradeComboAction(),
    RevertComboAction(),
    JoinEncounterAction(),
    LeaveEncounterAction(),
    ChallengeAction(),
    AcceptChallengeAction(),
    DeclineChallengeAction(),
    WithdrawChallengeAction(),
    YieldAction(),
    DuelStatusAction(),
    AcknowledgeRiskAction(),
    ProposeLethalDuelAction(),
    CastTechniqueAction(),
    ListCastableAction(),
    CombatStatusAction(),
    CombatCombosAction(),
    DemandRansomAction(),
    ComfortAction(),
    ListActsAction(),
    StartSceneAction(),
    FinishSceneAction(),
    GrantSceneGMAction(),
    MarkDecisiveCheckAction(),
    TruncatePrecaptureAction(),
    CreateEncounterAction(),
    BeginEncounterRoundAction(),
    ResolveEncounterRoundAction(),
    AddOpponentAction(),
    SpawnCreatureAction(),
    RemoveOpponentAction(),
    AddEncounterParticipantAction(),
    RemoveEncounterParticipantAction(),
    PauseEncounterAction(),
    UpdateEncounterSettingsAction(),
    EndEncounterAction(),
    PreviewOpponentDefaultsAction(),
    # #3387 — SENIOR-gated manual dramatic-beat trigger (GM fiat stopgap).
    GMTriggerDramaticBeatAction(),
    StagePropAction(),
    StagePropertyAction(),
    MarkSubstancePresentAction(),
    GMListSubstancesAction(),
    KindleResonanceAction(),
    GMListKindlingAction(),
    ConjureSubstanceAction(),
    HarvestPrimumAction(),
    EndorseAnimaRitualAction(),
    AttuneAnimaRitualAction(),
    CompleteStoryAction(),
    ResolveEpisodeAction(),
    PromoteEpisodeAction(),
    MarkBeatAction(),
    DeclareStakesAction(),
    RequestGMForCovenantAction(),
    ClaimGroupStoryRequestAction(),
    WithdrawGroupStoryRequestAction(),
    RunBeatAction(),
    GMListRunnableBeatsAction(),
    AdvanceClockAction(),
    ResolveAlterationAction(),
    SetScarLookAction(),
    RestAction(),
    ToggleFavoriteAction(),
    ToggleReactionAction(),
    ReactToWindowAction(),
    DeclareLabelAction(),
    ShiftLabelAction(),
    EndLabelAction(),
    AdvanceLabelAwarenessAction(),
    SetTieAllocationAction(),
    AdvanceRelationshipTierAction(),
    SetTieSummaryAction(),
    RelationshipBumpAction(),
    CreateJournalEntryAction(),
    RespondToJournalAction(),
    EditJournalEntryAction(),
    SetJournalDispositionAction(),
    SetRetortConsentAction(),
    SetCharacterGoalsAction(),
    LogGoalProgressAction(),
    CompleteGoalAction(),
    CreateQuirkAction(),
    UpdateQuirkAction(),
    DeleteQuirkAction(),
    AnnotateTaggedCheckAction(),
    EngageCovenantMembershipAction(),
    DisengageCovenantMembershipAction(),
    LeaveCovenantAction(),
    KickCovenantMemberAction(),
    AssignCovenantRankAction(),
    TransferTopRankAction(),
    StandDownBattleCovenantAction(),
    DepositCovenantFundsAction(),
    WithdrawCovenantFundsAction(),
    CreateEventAction(),
    ScheduleEventAction(),
    StartEventAction(),
    CompleteEventAction(),
    CancelEventAction(),
    InviteToEventAction(),
    RespondInvitationAction(),
    CaterEventAction(),
    ContributeGrandeurAction(),
    ManageTrainingAction(),
    AnswerMentoringAction(),
    PurchaseUnlockAction(),
    ClaimKudosAction(),
    NominateAction(),
    WithdrawNominationAction(),
    ClaimRandomSceneAction(),
    RerollRandomSceneAction(),
    SetPathIntentAction(),
    ClearPathIntentAction(),
    SelectPathAction(),
    KudosBalanceAction(),
    ListNominationsAction(),
    ListRandomSceneTargetsAction(),
    DuranceStatusAction(),
    ConveneDuranceAction(),
    start_npc_interaction,
    resolve_npc_offer,
    end_npc_interaction,
    org_invite_action,
    org_apply_action,
    org_join_action,
    org_leave_action,
    org_promote_action,
    org_demote_action,
    org_expel_action,
    issue_proclamation_action,
    declare_standing_action,
    org_appeal_lodge_action,
    org_appeal_signon_action,
    org_appeal_resolve_action,
    org_appeal_withdraw_action,
    intimidate,
    taunt,
    persuade,
    deceive,
    flirt,
    seduce,
    blackmail,
    boon,
    boon_con,
    boon_charm,
    boon_menace,
    vault_deposit,
    vault_withdraw,
    treasury_withdraw,
    deliver_collection,
    coerce,
    reveal_secret,
    CharmAssetAction(),
    SendAwayAction(),
    mint_accusation,
    SmearAction(),
    RefuteAccusationAction(),
    DenounceFramerAction(),
    FileCriminalAccusationAction(),
    ListRefutableAccusationsAction(),
    ListDenounceableFramesAction(),
    ListFrameEvidenceAction(),
    ListGossipAction(),
    SeekGossipAction(),
    PlantGossipAction(),
    SuppressGossipAction(),
    perform,
    entrance,
    restore_sense,
    settle,
    resolve_entry_flourish,
    # Consent requests the telnet social verbs open (#1337, #5350).
    IntimidateRequestAction(),
    TauntRequestAction(),
    PersuadeRequestAction(),
    DeceiveRequestAction(),
    FlirtRequestAction(),
    SeduceRequestAction(),
    PerformRequestAction(),
    EntranceRequestAction(),
    RestoreSenseRequestAction(),
    SettleRequestAction(),
    FeedRequestAction(),
    DrainRequestAction(),
    treat_condition,
    break_free,
    answer_condition_consent,
    take_breath,
    rally,
    SanctumInstallAction(),
    SanctumHomecomingAction(),
    SanctumPurgingAction(),
    SanctumWeaveAction(),
    SanctumDissolveAction(),
    SanctumAbsorbAction(),
    SanctumSeverAction(),
    # #1592 — battle system lifecycle: GM verbs + player declare.
    BeginBattleRoundAction(),
    ResolveBattleRoundAction(),
    ConcludeBattleAction(),
    DeclareBattleActionAction(),
    ChallengeChampionDuelAction(),
    OpenPlaceEncounterAction(),
    JoinPlaceEncounterAction(),
    BattleStatusAction(),
    ListPlaceEncountersAction(),
    BindMotifStyleAction(),
    UnbindMotifStyleAction(),
    ListMotifStylesAction(),
    BindMotifFacetAction(),
    UnbindMotifFacetAction(),
    StartRoomFeatureProjectAction(),
    RepairLabStationAction(),
    StartDefenseInstallationAction(),
    FundRoomWardAction(),
    BuyStockAction(),
    SellToFenceAction(),
    SellMaterialsAction(),
    BuyWareAction(),
    ListWareAction(),
    FinishWareAction(),
    SetServiceOfferAction(),
    ServiceCraftAction(),
    CommissionShipAction(),
    UpgradeShipAction(),
    RepairShipAction(),
    ShipStatusAction(),
    BindCompanionAction(),
    CompanionFightAction(),
    DeployCompanionAction(),
    ReleaseCompanionAction(),
    OrderCompanionAction(),
    # #2239 — in-play domain management + office delegation.
    AddDomainHoldingAction(),
    StartDomainImprovementAction(),
    AppointDomainOfficeAction(),
    VacateDomainOfficeAction(),
    # #696 gap 5 - post/relieve a MilitaryUnit garrisoning a domain.
    AssignGarrisonAction(),
    RelieveGarrisonAction(),
    # #696 gap 6 - steward material grants + the house-set asking price.
    GrantMaterialAction(),
    SetAskingPriceAction(),
    # #696 gap 3 - earned area elevation, the player-facing sibling of the
    # warrant-gated staff EditAreaAction level edit.
    DeclareElevationAction(),
    MountCompanionAction(),
    DismountCompanionAction(),
    PromoteSummonAction(),
    CompanionEmoteAction(),
    # #1866 — door lock/unlock telnet coverage.
    LockAction(),
    UnlockAction(),
    PickLockAction(),
    BreakExitAction(),
    OpenWindowAction(),
    CloseWindowAction(),
    # #2116 — gift/technique/thread-weaving acquisition surface.
    PurchaseGiftUnlockAction(),
    AcceptTechniqueOfferAction(),
    AcceptThreadWeavingOfferAction(),
    # #2118 — GM adjudication toolkit: catalog check invocation, awards, conditions.
    InvokeCatalogCheckAction(),
    GMAwardAction(),
    GMApplyConditionAction(),
    # #3431 — GM web parity: condition removal + the read seam that feeds its picker.
    GMRemoveConditionAction(),
    GMListConditionsAction(),
    # #3071 — consent-prompted GM summon: invite + target-side accept/decline.
    SummonPlayerAction(),
    AcceptGMSummonAction(),
    DeclineGMSummonAction(),
    # #2127 — GM scenario catalog: situation find/browse + suggestion inbox.
    FindSituationAction(),
    SubmitCatalogSuggestionAction(),
    # #3426 — GM story-NPC on-ramp: mint a Story NPC tenure-bound to the GM's account.
    MintStoryNPCAction(),
    # #4418: lending a major NPC to a Guide; asking to borrow one from the NPC roster.
    OfferNPCAction(),
    AnswerNPCLoanAction(),
    TakeBackNPCAction(),
    RequestNPCBorrowAction(),
    # #4418: a crowd gets a voice on the scene's cast list, lent like any story NPC.
    VoiceCrowdAction(),
    DescribeCrowdAction(),
    PlaceNPCInSceneAction(),
    # #3295 — scene check invocation: player self-checks, GM calls, proposals.
    SceneSelfCheckAction(),
    CallForCheckAction(),
    AnswerCheckCallAction(),
    DeclineCheckCallAction(),
    ProposeCheckAction(),
    # #2010 — GM battle staging: JUNIOR-gated catalog-pick-to-live-Battle actions.
    CreateBattleAction(),
    StageBattleMapAction(),
    StartGangTurfAction(),
    CallCrownVoteAction(),
    CastCrownVoteAction(),
    ApplyShadeUndeathAction(),
    SpawnBattleUnitsAction(),
    EnlistBattleParticipantAction(),
    BrowseBattleCatalogAction(),
    CollectFoodAction(),
    # #2846 — hazard-prompt responses (sunlight bane/allergy AFK guard).
    HazardEndureAction(),
    HazardRetreatAction(),
    # #2853 — appetite feeding (NPC-direct path; PC targets ride consent).
    FeedAction(),
    DrainAction(),
    # #2222 — portal anchor install/dissolve (travel_to's portal branch
    # itself dispatches through TravelAction, already registered above).
    InstallPortalAnchorAction(),
    DissolvePortalAnchorAction(),
    # #1855 — overworld travel / voyages.
    StartVoyageAction(),
    AdvanceLegAction(),
    CompleteVoyageAction(),
    AbandonVoyageAction(),
    # #2352 — voyage party formation.
    InviteToVoyageAction(),
    RespondVoyageInviteAction(),
    DepartVoyageAction(),
    # #2179 — vault access-list management.
    VaultAccessAddAction(),
    VaultAccessRemoveAction(),
    VaultAccessListAction(),
    # #2178 — NPC guard assignment.
    AssignGuardAction(),
    UnassignGuardAction(),
    ListGuardAssignmentsAction(),
    # #2989 — servant/doorman assignment + pampering ambience + expulsion.
    AssignServantAction(),
    UnassignServantAction(),
    ListServantAssignmentsAction(),
    AssignDoormanAction(),
    UnassignDoormanAction(),
    ListDoormanAssignmentsAction(),
    ServantPrepareMealAction(),
    ServantPrepareBathAction(),
    ExpelCharacterAction(),
    LiftExpulsionBarAction(),
    # #2820 — org tasking + spy networks (the `network` command family).
    ListOrgTasksAction(),
    IssueOrgTaskAction(),
    AssignTaskAgentAction(),
    AcceptOrgTaskAction(),
    PostListenerAction(),
    CollectHarvestAction(),
    SuppressListenerAction(),
    FlipListenerAction(),
    PlantRedHerringAction(),
    DetectListenersAction(),
    ClearRoomListenersAction(),
    # #2287 — death & unconsciousness core slice.
    WakeAction(),
    CarryBodyAction(),
    SetDownBodyAction(),
    # #2290 — dream realm.
    SleepAction(),
    DescendAction(),
    AscendAction(),
    DreamwalkAction(),
    RetireCharacterAction(),
    GiveDeathKudosAction(),
    # #3779: freeform prayer, and the GM-sent vision that may answer one.
    PrayAction(),
    SendVisionAction(),
    # #3777: a being's solo worship rite, performed in a live scene.
    PerformWorshipRiteAction(),
    # #3778: holy sites, a room's shrine and a building's temple.
    FoundShrineAction(),
    DissolveShrineAction(),
    DedicateTempleAction(),
    RevokeTempleAction(),
    # #4333 slice 2: pledges to a being and sacrifices at its shrine or temple.
    TakePledgeAction(),
    ClosePledgeAction(),
    SacrificeAction(),
    # #4341: renouncing a pact with a being.
    RenouncePactAction(),
    ManifestSetAction(),
    # #4333 slice 4: a stewarded being's table GM answers a closed pledge.
    AnswerBeingPromptAction(),
    # #4530: an item kept as a keepsake of a tie, deed, being, organization, person or place.
    DeclareKeepsakeAction(),
    ReleaseKeepsakeAction(),
    # #2289 — ceremonies (worship rites over the events/scenes chassis).
    OpenCeremonyAction(),
    CeremonyOfferingAction(),
    CeremonySpeechAction(),
    FinishCeremonyAction(),
    AbandonCeremonyAction(),
    ShowCeremonyAction(),
    OpenFuneralAction(),
    OpenBlessingAction(),
    OpenSermonAction(),
    OpenWeddingAction(),
    OpenCoronationAction(),
    OpenConversionAction(),
    OpenRiteAction(),
    RespondSeanceOfferAction(),
    # #2361 — post-CG worship conversion: consent gate for a PC-officiated rite.
    RespondConversionOfferAction(),
    # #2358 — wedding consent + divorce: unilateral union dissolution + prestige hits.
    RespondWeddingConsentOfferAction(),
    InitiateDivorceAction(),
    # #1985 — estates (the executor's will-reading settlement door).
    WillReadingAction(),
    # #2295 — voluntary asset sharing: introduce an owned asset to a co-present ally.
    IntroduceAssetAction(),
    # #1825 — accusation counter-play: the criminal's post-crime evidence moves
    # + the research-lab door into the counter-investigation.
    GatherEvidenceAction(),
    DisposeEvidenceAction(),
    StartInvestigationAction(),
    StartFrameJobAction(),
    ProduceCaseEvidenceAction(),
    ExamineEvidenceAction(),
    # #2219 — inter-domain food transfer.
    TransferFoodAction(),
    # #2356 — speaker queue: room-scoped turn-order utility.
    OpenSpeakerQueueAction(),
    CloseSpeakerQueueAction(),
    JoinSpeakerQueueAction(),
    LeaveSpeakerQueueAction(),
    AdvanceSpeakerQueueAction(),
    SkipSpeakerAction(),
    # #2449 — staff world-builder canvas: create/edit area, dig/link/place/edit/
    # remove world rooms, promote to AUTHORED.
    CreateAreaAction(),
    EditAreaAction(),
    StaffDigRoomAction(),
    StaffEditRoomAction(),
    StaffLinkRoomsAction(),
    StaffUnlinkRoomsAction(),
    StaffRenameExitAction(),
    StaffPlaceRoomAction(),
    StaffPublishRoomAction(),
    StaffRemoveRoomAction(),
    StaffRemoveAreaAction(),
    StaffMoveRoomAction(),
    StaffSetRoomStatAction(),
    StaffAddPlaceAction(),
    StaffEditPlaceAction(),
    StaffRemovePlaceAction(),
    StaffAddAmbientLineAction(),
    StaffRemoveAmbientLineAction(),
    StaffAddAmbientEmitAction(),
    StaffRemoveAmbientEmitAction(),
    StaffAddAmbientConditionAction(),
    StaffRemoveAmbientConditionAction(),
    StaffSetRoomDescVariantAction(),
    StaffRemoveRoomDescVariantAction(),
    StaffInstallRoomFeatureAction(),
    StaffRemoveRoomFeatureAction(),
    StaffAssignFunctionaryAction(),
    StaffRemoveFunctionaryAction(),
    StaffSetTravelHubAction(),
    StaffSetRoomBlueprintAction(),
    StaffSetStartingRoomAction(),
    StaffSetExitDetailAction(),
    StaffDuplicateRoomAction(),
    StaffBatchDigAction(),
    PromoteRoomAction(),
    PromoteAreaAction(),
    AuthorClueAction(),
    StaffPlaceClueAction(),
    StaffRemoveClueAction(),
    StaffPlaceClueTriggerAction(),
    StaffRemoveClueTriggerAction(),
    StaffPlacePortalAnchorAction(),
    StaffRemovePortalAnchorAction(),
    # #3983 Almanach de Catenys: staff house builder — plant/name/batch rungs,
    # edit the house record, swear fealty, describe demesnes, add holdings,
    # plan estates, author kin, publish/unpublish.
    # #4242 the world map: region maps, footprints, paint (the upload is an endpoint).
    AtlasCreateRegionMapAction(),
    AtlasCarveFootprintAction(),
    AtlasClearFootprintAction(),
    AtlasRestoreFootprintAction(),
    AtlasMoveSeatAction(),
    AtlasPaintTerrainAction(),
    AtlasPaintRiverAction(),
    AtlasResetRiversAction(),
    AlmanachPlantRungAction(),
    AlmanachBatchUnclaimedAction(),
    AlmanachNameRungAction(),
    AlmanachAssignHolderAction(),
    AlmanachSiteHoldingAction(),
    AlmanachRenameHoldingAction(),
    AlmanachSetCapacityAction(),
    AlmanachOpenRegionalEventAction(),
    AlmanachCloseRegionalEventAction(),
    AlmanachRemoveHoldingAction(),
    AlmanachDeleteRungAction(),
    AlmanachMoveRungAction(),
    AlmanachCharterFiefAction(),
    AlmanachUncharterFiefAction(),
    AlmanachRecordClaimAction(),
    AlmanachWithdrawClaimAction(),
    AlmanachLayOutAction(),
    AlmanachSetStationAction(),
    AlmanachSetPledgedLiegeAction(),
    AlmanachVacateHolderAction(),
    AlmanachEditHouseAction(),
    AlmanachSwearAction(),
    AlmanachDescribeDemesneAction(),
    AlmanachAddHoldingAction(),
    AlmanachPlanEstateAction(),
    AlmanachEditKinAction(),
    AlmanachPublishAction(),
    # #4239 every family, every person: create a family (with or without its
    # organization and holding), kin from nothing, links, status, tier,
    # appable, sheet, holder; the crime ladder's ward, gangs and crew slots.
    AlmanachCreateFamilyAction(),
    AlmanachFoundOrganizationAction(),
    AlmanachCreateKinAction(),
    AlmanachLinkKinAction(),
    AlmanachCorrectKinAction(),
    AlmanachSetStatusAction(),
    AlmanachPromoteKinAction(),
    AlmanachSetAppableAction(),
    AlmanachAttachSheetAction(),
    AlmanachSetHolderAction(),
    AlmanachClaimWardAction(),
    AlmanachAddGangAction(),
    AlmanachOpenCrewSlotAction(),
    AlmanachEditPersonAction(),
    # #2450 — GM story builder: create/edit/remove story areas + dig/edit story rooms.
    CreateStoryAreaAction(),
    EditStoryAreaAction(),
    RemoveStoryAreaAction(),
    StoryDigRoomAction(),
    StoryEditRoomAction(),
    StoryLinkRoomsAction(),
    StoryUnlinkRoomsAction(),
    StoryPlaceRoomAction(),
    StoryRemoveRoomAction(),
    GrantStoryRoomAccessAction(),
    RevokeStoryRoomAccessAction(),
    JoinStoryRoomAction(),
    LeaveStoryRoomAction(),
    SpinUpSceneRoomAction(),
    CloseSceneRoomAction(),
    # #3286 — player-postable bulletin boards.
    PostToBoardAction(),
    EditBoardPostAction(),
    RemoveBoardPostAction(),
    ListBoardAction(),
    ReadBoardPostAction(),
    # #3289 — IC missives.
    SendMissiveAction(),
    ReplyMissiveAction(),
    ReadMissiveAction(),
    AcceptMissiveAction(),
    RefuseMissiveAction(),
    # #3299 - player channels (account-authorized: actor=None, account kwarg).
    PostToChannelAction(),
    JoinChannelAction(),
    LeaveChannelAction(),
    SetChannelMuteAction(),
    SetChannelIdentityAction(),
    DeleteChannelMessageAction(),
    BanChannelAuthorAction(),
]

# Lookup by key
ACTIONS_BY_KEY: dict[str, Action] = {a.key: a for a in _ALL_ACTIONS}

# Lookup by target type — actions that could apply to this type of target
ACTIONS_BY_TARGET_TYPE: dict[TargetType, list[Action]] = {}
for _action in _ALL_ACTIONS:
    ACTIONS_BY_TARGET_TYPE.setdefault(_action.target_type, []).append(_action)

# Social ActionTemplate-backed singletons indexed by their ``template_name``, the name
# the seed gives a new row. A template names its coded action by its ``key`` column
# (#5381), and ``social_action_for_template`` reads that first; this map is how a row
# that holds no key (one made by name, before the column existed or by a test factory)
# is still translated back to its registry action, so the dispatch ``action_key`` is
# never a mangled ``name.lower()`` (#1172).
SOCIAL_ACTIONS_BY_TEMPLATE_NAME: dict[str, Action] = {
    a.template_name: a
    for a in (
        intimidate,
        taunt,
        persuade,
        deceive,
        flirt,
        seduce,
        blackmail,
        FeedAction(),
        DrainAction(),
        perform,
        entrance,
        restore_sense,
        # #2540 slice 3: `boon` was previously absent here — its lowercased-fallback
        # key in _scene_actions (player_interface.py) happens to equal its real
        # registry key ("boon" == "boon".lower()), so it worked by coincidence. The
        # three ask flavors below do NOT have that luck ("Con a Boon".lower() !=
        # "boon_con"), so they MUST be here; `boon` is added alongside them for the
        # same robustness every other entry in this map already has.
        boon,
        boon_con,
        boon_charm,
        boon_menace,
    )
}


def get_action(key: str) -> Action | None:
    """Look up an action by its key."""
    return ACTIONS_BY_KEY.get(key)


def social_action_for_template(template: ActionTemplate) -> Action | None:
    """The coded action an ActionTemplate resolves through, or None (#5381).

    By the template's own ``key`` when it holds one, so the row's name is free to change.
    A row that holds no key is matched by its name (``SOCIAL_ACTIONS_BY_TEMPLATE_NAME``).
    """
    if template.key:
        return ACTIONS_BY_KEY.get(template.key)
    return SOCIAL_ACTIONS_BY_TEMPLATE_NAME.get(template.name)


def get_actions_for_target_type(target_type: TargetType) -> list[Action]:
    """Return all actions that operate on the given target type."""
    return list(ACTIONS_BY_TARGET_TYPE.get(target_type, []))
