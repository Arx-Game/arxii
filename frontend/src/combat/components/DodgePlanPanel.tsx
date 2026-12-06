/**
 * DodgePlanPanel — "Reactions" (#4676, demo Screen 3).
 *
 * The dodge itself is automatic on the server; this sets whether to dodge and where to
 * land, through the `combat_dodge` registry action. Shown only when the viewer's own
 * participant row carries a `dodge_plan` (the server sends it to its owner only, and
 * only when something she has lets her dodge).
 *
 * #5066: the technique answering her dodges, whether to keep dodging into Soulfray, and
 * an automatic defensive thread pull, all through the `dodge_settings` registry action.
 *
 * #5424: the stance is held across the fight, so turning magic off in defense in a lethal
 * fight asks first. The off option stops only magic (techniques, the Phase Step ward, gear that
 * costs anima); trained movement and plain gear keep moving her.
 * Combat never pauses for a dodge, so this is the one place the question is asked.
 */

import { useState } from 'react';
import { toast } from 'sonner';
import { Switch } from '@/components/ui/switch';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { cn } from '@/lib/utils';
import type { components } from '@/generated/api';
import { isDispatchFailure, type DispatchActionRequest, type DispatchResult } from '@/combat/types';
import { dodgeRequest, dodgeSettingsRequest } from '@/combat/dodging';
import { SoulfrayAcceptGate } from '@/combat/components/SoulfrayAcceptGate';

type DodgePlan = components['schemas']['DodgePlan'];

export interface DodgePlanPanelProps {
  plan: DodgePlan | null;
  /** The viewer's own place now: the first option is always where she stands. */
  currentPositionId: number | null;
  isLocked: boolean;
  dispatchAction: (params: DispatchActionRequest) => Promise<DispatchResult>;
  onDispatched?: () => void;
  /** The fight can kill: dropping the held stance then asks for confirmation first. */
  lethal?: boolean;
}

export function DodgePlanPanel({
  plan,
  currentPositionId,
  isLocked,
  dispatchAction,
  onDispatched,
  lethal = false,
}: DodgePlanPanelProps) {
  const send = (kwargs: Record<string, unknown>) => {
    dispatchPlan(dodgeRequest(kwargs));
  };

  const dispatchPlan = (request: DispatchActionRequest) => {
    dispatchAction(request)
      .then((result) => {
        if (isDispatchFailure(result)) {
          toast.error(result.message ?? 'That plan was refused.');
          return;
        }
        onDispatched?.();
      })
      .catch((err: unknown) => {
        toast.error(err instanceof Error ? err.message : 'That plan was refused.');
      });
  };

  return (
    <section className="space-y-1.5" data-testid="reactions">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
        Reactions
      </h3>
      {plan && (
        <DodgeSection
          plan={plan}
          currentPositionId={currentPositionId}
          isLocked={isLocked}
          lethal={lethal}
          send={send}
          sendSettings={(kwargs) => dispatchPlan(dodgeSettingsRequest(kwargs))}
        />
      )}
    </section>
  );
}

type Send = (kwargs: Record<string, unknown>) => void;

function DodgeSection({
  plan,
  currentPositionId,
  isLocked,
  lethal,
  send,
  sendSettings,
}: {
  plan: DodgePlan;
  currentPositionId: number | null;
  isLocked: boolean;
  lethal: boolean;
  send: Send;
  sendSettings: Send;
}) {
  const [confirmingDrop, setConfirmingDrop] = useState(false);
  const elsewhere = plan.options.filter((option) => option.id !== currentPositionId);
  const inPlace = plan.enabled && plan.landing_id === null;

  return (
    <div className="space-y-1.5" data-testid="dodge-plan">
      {plan.soulfray_check_in && (
        <SoulfrayAcceptGate
          warning={plan.soulfray_check_in}
          body="Your automatic dodges cast into Soulfray."
          acceptLabel="Keep dodging into Soulfray"
          accepted={plan.into_soulfray}
          onAcceptChange={(on) => sendSettings({ into_soulfray: on })}
          disabled={isLocked}
          testId="dodge-soulfray-check-in"
          checkboxTestId="dodge-soulfray-check-in-toggle"
        />
      )}
      <DodgeOption
        label="Dodge in place"
        chosen={inPlace}
        disabled={isLocked}
        testId="dodge-in-place"
        onClick={() => send({})}
      />
      {elsewhere.map((option) => (
        <DodgeOption
          key={option.id}
          label={`Dodge to ${option.name}`}
          chosen={plan.enabled && plan.landing_id === option.id}
          disabled={isLocked}
          testId={`dodge-to-${option.id}`}
          onClick={() => send({ position_id: option.id })}
        />
      ))}
      {/* TODO(5424-copy) */}
      <DodgeOption
        label="No magic in defense"
        chosen={!plan.enabled}
        disabled={isLocked}
        testId="dodge-off"
        onClick={() => (lethal && plan.enabled ? setConfirmingDrop(true) : send({ dodge: false }))}
      />
      <AlertDialog open={confirmingDrop} onOpenChange={setConfirmingDrop}>
        <AlertDialogContent data-testid="dodge-drop-confirm">
          <AlertDialogHeader>
            {/* TODO(5424-copy) */}
            <AlertDialogTitle>Defend without magic in a deadly fight</AlertDialogTitle>
            {/* TODO(5424-copy) */}
            <AlertDialogDescription>
              Attacks that land on you can kill. Your magic won't help you defend until you turn it
              on again.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            {/* TODO(5424-copy) */}
            <AlertDialogCancel>Keep using magic</AlertDialogCancel>
            {/* TODO(5424-copy) */}
            <AlertDialogAction
              data-testid="dodge-drop-confirm-action"
              onClick={() => send({ dodge: false })}
            >
              Defend without magic
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
      <p className="text-xs text-muted-foreground" data-testid="dodge-cost">
        {plan.cost_line}
      </p>
      {plan.techniques.length > 0 && (
        <DodgeTechniquePicker plan={plan} isLocked={isLocked} sendSettings={sendSettings} />
      )}
      <div className="flex items-center gap-2 text-sm">
        <Switch
          id="dodge-into-soulfray"
          data-testid="dodge-into-soulfray"
          checked={plan.into_soulfray}
          disabled={isLocked}
          onCheckedChange={(on) => sendSettings({ into_soulfray: on })}
        />
        <label htmlFor="dodge-into-soulfray">Dodge even into Soulfray</label>
      </div>
      <AutoPullControls plan={plan} isLocked={isLocked} sendSettings={sendSettings} />
    </div>
  );
}

function DodgeTechniquePicker({
  plan,
  isLocked,
  sendSettings,
}: {
  plan: DodgePlan;
  isLocked: boolean;
  sendSettings: Send;
}) {
  const chosen = plan.techniques.find((t) => t.id === plan.technique_id) ?? null;

  return (
    <div className="space-y-1" data-testid="dodge-technique">
      <div className="flex items-center gap-2">
        <span className="text-xs text-muted-foreground">Dodge with</span>
        <Select
          value={chosen ? String(chosen.id) : ''}
          onValueChange={(value) => sendSettings({ technique_id: Number(value) })}
          disabled={isLocked}
        >
          <SelectTrigger
            data-testid="dodge-technique-select"
            aria-label="Dodge with"
            className="h-8 flex-1 text-xs"
          >
            <SelectValue placeholder="Choose a technique" />
          </SelectTrigger>
          <SelectContent>
            {plan.techniques.map((technique) => (
              <SelectItem key={technique.id} value={String(technique.id)}>
                {technique.is_default ? `${technique.name} (default)` : technique.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {chosen && !chosen.is_default && (
          <button
            type="button"
            data-testid="dodge-technique-save-default"
            disabled={isLocked}
            onClick={() => sendSettings({ technique_id: chosen.id, save_default: true })}
            className="rounded border border-border px-2 py-1 text-xs hover:bg-muted/50 disabled:cursor-not-allowed disabled:opacity-50"
          >
            Save as my default
          </button>
        )}
      </div>
    </div>
  );
}

const PULL_TIERS = [1, 2, 3] as const;

function AutoPullControls({
  plan,
  isLocked,
  sendSettings,
}: {
  plan: DodgePlan;
  isLocked: boolean;
  sendSettings: Send;
}) {
  const [tier, setTier] = useState<number>(plan.auto_pull_tier ?? 1);

  return (
    <div className="space-y-1" data-testid="dodge-auto-pull">
      <div className="flex items-center gap-2 text-sm">
        <Switch
          id="dodge-auto-pull"
          data-testid="dodge-auto-pull-toggle"
          checked={plan.auto_pull}
          disabled={isLocked}
          onCheckedChange={(on) =>
            sendSettings(on ? { auto_pull: true, pull_tier: tier } : { auto_pull: false })
          }
        />
        <label htmlFor="dodge-auto-pull">Pull threads for defense when attacked</label>
        <Select
          value={String(tier)}
          onValueChange={(value) => {
            setTier(Number(value));
            if (plan.auto_pull) sendSettings({ auto_pull: true, pull_tier: Number(value) });
          }}
          disabled={isLocked}
        >
          <SelectTrigger
            data-testid="dodge-auto-pull-tier"
            aria-label="Tier"
            className="h-8 w-24 text-xs"
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {PULL_TIERS.map((t) => (
              <SelectItem key={t} value={String(t)}>
                Tier {t}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
    </div>
  );
}

function DodgeOption({
  label,
  chosen,
  disabled,
  testId,
  onClick,
}: {
  label: string;
  chosen: boolean;
  disabled: boolean;
  testId: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      data-testid={testId}
      aria-pressed={chosen}
      disabled={disabled}
      onClick={onClick}
      className={cn(
        'w-full rounded border px-3 py-1.5 text-left text-sm',
        chosen ? 'border-primary bg-primary/10 font-medium' : 'border-border hover:bg-muted/50',
        disabled && 'cursor-not-allowed opacity-50'
      )}
    >
      {label}
    </button>
  );
}
