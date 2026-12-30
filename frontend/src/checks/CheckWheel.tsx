import { LabelParts } from '@/components/LabelParts';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { motion, useReducedMotion } from 'framer-motion';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  NO_DESCRIPTION,
} from '@/components/ui/dialog';
import { usePlayPreferences } from '@/game/playPreferences';
import { cn } from '@/lib/utils';
import { useAccount, useAppDispatch, useAppSelector } from '@/store/hooks';
import { dismissRoulette, requestSkip, setRouletteLanded } from '@/store/rouletteSlice';
import { CanKillMark } from './CanKillMark';
import { DifficultyWord } from './DifficultyWord';
import { levelColor } from './levelColors';
import { isOwnRoll, useViewerPersonaIds } from './useViewerPersonaIds';
import type { CheckWheelLevel, CheckWheelOutcome, CheckWheelPayload } from './types';

const LEVEL_SPIN_SECONDS = 6;
const OUTCOME_SPIN_SECONDS = 4;
const MIN_FULL_ROTATIONS = 4;
const LANDING_FRACTION_MIN = 0.2;
const LANDING_FRACTION_MAX = 0.8;
const SPIN_EASE: [number, number, number, number] = [0.12, 0, 0.08, 1];
const ARC_STEP_DEGREES = 4;
const FULL_CIRCLE_DEGREES = 359.99;
const UNKNOWN_SLICE_CLASS = 'bg-stone-600';
const OUTCOME_SLICE_OPACITIES = [1, 0.75, 0.55, 0.4];

type Stage = 'levels' | 'outcomes' | 'done';

interface WheelSlice {
  weight: number;
  className: string;
  opacity: number;
}

interface PlacedSlice extends WheelSlice {
  /** Degrees clockwise from 12 o'clock. */
  start: number;
  sweep: number;
}

function placeSlices(slices: WheelSlice[]): PlacedSlice[] {
  const total = slices.reduce((sum, slice) => sum + slice.weight, 0);
  let cursor = 0;
  return slices.map((slice) => {
    const sweep = total > 0 ? (slice.weight / total) * 360 : 0;
    const placed = { ...slice, start: cursor, sweep };
    cursor += sweep;
    return placed;
  });
}

/** A point on the disc in a 0 to 100 box, `angle` degrees clockwise from 12 o'clock. */
function point(angle: number, radius: number): [number, number] {
  const radians = (angle * Math.PI) / 180;
  return [50 + radius * Math.sin(radians), 50 - radius * Math.cos(radians)];
}

function slicePolygon(start: number, sweep: number): string {
  const points = ['50% 50%'];
  const steps = Math.max(1, Math.ceil(sweep / ARC_STEP_DEGREES));
  for (let step = 0; step <= steps; step += 1) {
    const [x, y] = point(start + (sweep * step) / steps, 50);
    points.push(`${x}% ${y}%`);
  }
  return `polygon(${points.join(', ')})`;
}

function randomLandingFraction(): number {
  // Cosmetic only: the server already resolved the outcome; this varies where the pointer
  // stops inside that slice.
  const roll = Math.random(); // NOSONAR cosmetic landing offset, not crypto
  return LANDING_FRACTION_MIN + roll * (LANDING_FRACTION_MAX - LANDING_FRACTION_MIN);
}

interface WheelDiscProps {
  slices: WheelSlice[];
  landedIndex: number;
  /** False opens the disc already landed. */
  spin: boolean;
  seconds: number;
  skipRequested: boolean;
  onDone: () => void;
  testId: string;
  label: string;
}

/** A pie of weighted slices that turns until `landedIndex` sits under the pointer. */
function WheelDisc({
  slices,
  landedIndex,
  spin,
  seconds,
  skipRequested,
  onDone,
  testId,
  label,
}: WheelDiscProps) {
  const prefersReducedMotion = useReducedMotion();
  const doneRef = useRef(false);
  const landingFractionRef = useRef<number | null>(null);
  if (landingFractionRef.current === null) landingFractionRef.current = randomLandingFraction();

  const placed = useMemo(() => placeSlices(slices), [slices]);
  const landed = placed[landedIndex] ?? placed[0];
  const landingAngle = landed ? landed.start + landed.sweep * landingFractionRef.current : 0;
  const targetRotation = -(MIN_FULL_ROTATIONS * 360 + landingAngle);
  const snap = !spin || skipRequested || Boolean(prefersReducedMotion);

  useEffect(() => {
    const finish = () => {
      if (doneRef.current) return;
      doneRef.current = true;
      onDone();
    };
    if (snap) {
      finish();
      return undefined;
    }
    const timer = setTimeout(finish, seconds * 1000);
    return () => clearTimeout(timer);
  }, [snap, seconds, onDone]);

  return (
    <div className="relative size-[190px] shrink-0" role="img" aria-label={label}>
      <div
        className="absolute -top-1 left-1/2 z-10 h-0 w-0 -translate-x-1/2 border-x-[8px] border-t-[14px] border-x-transparent border-t-foreground"
        aria-hidden="true"
      />
      <motion.div
        key={snap ? 'landed' : 'spinning'}
        initial={{ rotate: snap ? targetRotation : 0 }}
        animate={{ rotate: targetRotation }}
        transition={snap ? { duration: 0 } : { duration: seconds, ease: SPIN_EASE }}
        className="relative size-full overflow-hidden rounded-full"
        style={{ transformOrigin: '50% 50%' }}
        data-testid={testId}
        data-landing-angle={landingAngle}
      >
        {placed.map((slice, index) => (
          <div
            key={index}
            className={cn(
              'absolute inset-0',
              slice.className,
              slice.sweep >= FULL_CIRCLE_DEGREES && 'rounded-full'
            )}
            style={{
              opacity: slice.opacity,
              clipPath:
                slice.sweep >= FULL_CIRCLE_DEGREES
                  ? undefined
                  : slicePolygon(slice.start, slice.sweep),
            }}
          />
        ))}
        {placed.length > 1 ? (
          <svg viewBox="0 0 100 100" className="absolute inset-0 size-full" aria-hidden="true">
            {placed.map((slice, index) => {
              const [x, y] = point(slice.start, 50);
              return (
                <line
                  key={index}
                  x1={50}
                  y1={50}
                  x2={x}
                  y2={y}
                  className="stroke-background"
                  strokeWidth={1.2}
                />
              );
            })}
          </svg>
        ) : null}
      </motion.div>
      <div
        className="absolute left-1/2 top-1/2 size-[30%] -translate-x-1/2 -translate-y-1/2 rounded-full border border-border bg-card"
        aria-hidden="true"
      />
    </div>
  );
}

function Chip({ children, unknown }: { children: string; unknown?: boolean }) {
  return (
    <span
      className={cn(
        'rounded border px-1.5 py-px text-[12.5px]',
        unknown
          ? 'border-dashed font-bold text-muted-foreground'
          : 'border-border bg-muted text-foreground'
      )}
    >
      {children}
    </span>
  );
}

interface OutcomeChipProps {
  outcome: CheckWheelOutcome;
  /** The label the "?" turns over to, once the wheel has landed on it. */
  revealed: string | null;
}

function OutcomeChip({ outcome, revealed }: OutcomeChipProps) {
  if (outcome.hidden) {
    return revealed ? <Chip>{revealed}</Chip> : <Chip unknown>?</Chip>;
  }
  return <Chip>{outcome.label ?? ''}</Chip>;
}

function CanKillTag() {
  return (
    <span className="ml-1.5">
      <CanKillMark />
    </span>
  );
}

function rowClasses(hit: boolean): string {
  return cn(
    'grid grid-cols-[9px_1fr_2.5rem] items-start gap-2 rounded px-1.5 py-1 text-[13px]',
    hit && 'bg-muted outline outline-1 outline-border'
  );
}

interface LevelRowsProps {
  levels: CheckWheelLevel[];
  landedLevel: number;
  landedOutcomeIndex: number | null;
  revealedLabel: string | null;
  landed: boolean;
  done: boolean;
}

function LevelRows({
  levels,
  landedLevel,
  landedOutcomeIndex,
  revealedLabel,
  landed,
  done,
}: LevelRowsProps) {
  return (
    <div className="flex min-w-min flex-1 flex-col gap-0.5" data-testid="check-wheel-levels">
      {levels.map((level) => {
        const hit = landed && level.success_level === landedLevel;
        return (
          <div
            key={level.success_level}
            className={rowClasses(hit)}
            data-testid="wheel-level-row"
            data-hit={hit}
          >
            <span
              aria-hidden="true"
              className={cn('mt-1.5 size-[9px] rounded-sm', levelColor(level.success_level).bg)}
            />
            <span className="flex flex-col gap-1">
              <span className="whitespace-nowrap">
                {level.name}
                {level.can_kill ? <CanKillTag /> : null}
              </span>
              {level.outcomes.length > 0 ? (
                <span className="flex flex-wrap gap-1.5">
                  {level.outcomes.map((outcome, index) => (
                    <OutcomeChip
                      key={index}
                      outcome={outcome}
                      revealed={
                        done && level.success_level === landedLevel && index === landedOutcomeIndex
                          ? revealedLabel
                          : null
                      }
                    />
                  ))}
                </span>
              ) : null}
            </span>
            <span
              className="text-right text-xs tabular-nums text-muted-foreground"
              data-testid="level-percent"
            >
              {`${level.percent}%`}
            </span>
          </div>
        );
      })}
    </div>
  );
}

interface OutcomeRowsProps {
  outcomes: CheckWheelOutcome[];
  slices: WheelSlice[];
  landedIndex: number;
  revealedLabel: string | null;
  landed: boolean;
}

function OutcomeRows({ outcomes, slices, landedIndex, revealedLabel, landed }: OutcomeRowsProps) {
  return (
    <div className="flex min-w-[170px] flex-1 flex-col gap-0.5" data-testid="check-wheel-outcomes">
      {outcomes.map((outcome, index) => {
        const hit = landed && index === landedIndex;
        return (
          <div
            key={index}
            className={rowClasses(hit)}
            data-testid="wheel-outcome-row"
            data-hit={hit}
          >
            <span
              aria-hidden="true"
              className={cn('mt-1.5 size-[9px] rounded-sm', slices[index].className)}
              style={{ opacity: slices[index].opacity }}
            />
            <span>
              <OutcomeChip outcome={outcome} revealed={hit ? revealedLabel : null} />
            </span>
            <span className="text-right text-xs tabular-nums text-muted-foreground">
              {`${outcome.percent}%`}
            </span>
          </div>
        );
      })}
    </div>
  );
}

/** Whether the viewer rolled this wheel and one of its results can kill. */
function isOwnLethalWheel(
  payload: CheckWheelPayload,
  viewerPersonaIds: ReadonlySet<number>
): boolean {
  return (
    isOwnRoll(payload.roller_persona_id, viewerPersonaIds) &&
    payload.levels.some((level) => level.can_kill)
  );
}

interface WheelBodyProps {
  payload: CheckWheelPayload;
  ownLethal: boolean;
  skipRequested: boolean;
  onStageChange: (done: boolean) => void;
}

function WheelDiscovery({ discovery }: { discovery: WheelBodyProps['payload']['discovery'] }) {
  return discovery ? (
    <div
      data-testid="check-wheel-discovery"
      className="flex flex-col gap-0.5 rounded-lg border border-yellow-600 bg-yellow-100 px-3 py-2 text-[13px] text-yellow-950 dark:bg-yellow-950/40 dark:text-yellow-200"
    >
      <b>
        <LabelParts>
          {'Discovery'}
          {discovery.name}
        </LabelParts>
      </b>
      <span>{`First found by ${discovery.found_by}`}</span>
    </div>
  ) : null;
}

function WheelBody({ payload, ownLethal, skipRequested, onStageChange }: WheelBodyProps) {
  const account = useAccount();
  const { preferences } = usePlayPreferences(account?.id);

  const levels = payload.levels;
  const landedLevelIndex = Math.max(
    0,
    levels.findIndex((level) => level.success_level === payload.landed_level)
  );
  const landedLevel = levels[landedLevelIndex];
  const landedOutcomeIndex = payload.landed_outcome_index;
  const lowerOutcomes = landedLevel.outcomes;
  const hasSecondSpin =
    lowerOutcomes.length > 1 &&
    landedOutcomeIndex !== null &&
    landedOutcomeIndex >= 0 &&
    landedOutcomeIndex < lowerOutcomes.length;
  const landedOutcome =
    landedOutcomeIndex !== null ? (lowerOutcomes[landedOutcomeIndex] ?? null) : null;
  const singleOutcome = lowerOutcomes.length === 1 ? lowerOutcomes[0] : null;
  const resultOutcome = hasSecondSpin ? landedOutcome : singleOutcome;
  const resultLabel = resultOutcome?.hidden
    ? payload.revealed_label
    : (resultOutcome?.label ?? null);

  const animate = preferences.wheelAnimation || ownLethal;

  const [stage, setStage] = useState<Stage>(animate ? 'levels' : 'done');
  const done = stage === 'done';

  useEffect(() => {
    onStageChange(done);
  }, [done, onStageChange]);

  const handleLevelsDone = useCallback(() => {
    setStage((current) => {
      if (current !== 'levels') return current;
      return hasSecondSpin ? 'outcomes' : 'done';
    });
  }, [hasSecondSpin]);
  const handleOutcomesDone = useCallback(() => {
    setStage('done');
  }, []);

  const levelSlices = useMemo<WheelSlice[]>(
    () =>
      levels.map((level) => ({
        weight: level.weight,
        className: levelColor(level.success_level).bg,
        opacity: 1,
      })),
    [levels]
  );
  const outcomeSlices = useMemo<WheelSlice[]>(
    () =>
      lowerOutcomes.map((outcome, index) => ({
        weight: outcome.weight,
        className: outcome.hidden ? UNKNOWN_SLICE_CLASS : levelColor(landedLevel.success_level).bg,
        opacity: outcome.hidden
          ? 1
          : OUTCOME_SLICE_OPACITIES[index % OUTCOME_SLICE_OPACITIES.length],
      })),
    [lowerOutcomes, landedLevel.success_level]
  );

  const showLower = hasSecondSpin && stage !== 'levels';
  const resultColor = levelColor(landedLevel.success_level);

  return (
    <div className="flex flex-col items-stretch gap-4 py-2">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span>{payload.check_name}</span>
        {payload.difficulty_word !== null ? (
          <DifficultyWord word={payload.difficulty_word} gap={payload.rank_gap} />
        ) : null}
      </div>

      <div className="flex flex-wrap items-center gap-4">
        <WheelDisc
          slices={levelSlices}
          landedIndex={landedLevelIndex}
          spin={animate}
          seconds={LEVEL_SPIN_SECONDS}
          skipRequested={skipRequested && !ownLethal}
          onDone={handleLevelsDone}
          testId="check-wheel-level-disc"
          label="Results"
        />
        <LevelRows
          levels={levels}
          landedLevel={payload.landed_level}
          landedOutcomeIndex={landedOutcomeIndex}
          revealedLabel={payload.revealed_label}
          landed={stage !== 'levels'}
          done={done}
        />
      </div>

      {showLower ? (
        <div className="flex flex-wrap items-center gap-4">
          <WheelDisc
            slices={outcomeSlices}
            landedIndex={landedOutcomeIndex ?? 0}
            spin={animate}
            seconds={OUTCOME_SPIN_SECONDS}
            skipRequested={skipRequested && !ownLethal}
            onDone={handleOutcomesDone}
            testId="check-wheel-outcome-disc"
            label={`${landedLevel.name} outcomes`}
          />
          <OutcomeRows
            outcomes={lowerOutcomes}
            slices={outcomeSlices}
            landedIndex={landedOutcomeIndex ?? 0}
            revealedLabel={payload.revealed_label}
            landed={done}
          />
        </div>
      ) : null}

      {done ? (
        <motion.div
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.4 }}
          className="flex flex-col gap-3"
        >
          <div
            data-testid="check-wheel-result"
            className={cn(
              'flex flex-wrap items-baseline gap-x-1.5 rounded-lg border px-3 py-2.5',
              resultColor.border,
              resultColor.bg,
              resultColor.text
            )}
          >
            {/* Not `section-label`: its grey would win over the result's own colour. */}
            <span className="text-[0.8125rem] font-semibold">
              {landedLevel.name}
              {resultLabel ? ':' : ''}
            </span>
            {resultLabel ? <span className="text-base font-semibold">{resultLabel}</span> : null}
          </div>
          <WheelDiscovery discovery={payload.discovery} />
        </motion.div>
      ) : null}
    </div>
  );
}

/**
 * The modal for the check wheel (`roulette_result`): one wheel over the success levels
 * with every outcome named, a second wheel among the landed level's outcomes when it has
 * several, then the result. Wheels show one at a time; the next opens when one is
 * dismissed.
 */
export function CheckWheel() {
  const dispatch = useAppDispatch();
  const current = useAppSelector((state) => state.roulette.current);
  const skipRequested = useAppSelector((state) => state.roulette.skipRequested);
  const viewerPersonaIds = useViewerPersonaIds();
  const account = useAccount();
  const { preferences } = usePlayPreferences(account?.id);
  const [done, setDone] = useState(false);
  const [instance, setInstance] = useState(0);
  const ownLethal = current !== null && isOwnLethalWheel(current, viewerPersonaIds);
  // With other people's rolls switched off their wheel never opens, their own lethal ones
  // included.
  const hidden =
    current !== null &&
    !preferences.showOthersRolls &&
    !isOwnRoll(current.roller_persona_id, viewerPersonaIds);

  useEffect(() => {
    if (hidden) dispatch(dismissRoulette());
  }, [hidden, current, dispatch]);

  useEffect(() => {
    dispatch(setRouletteLanded(done));
  }, [done, dispatch]);

  const handleDismiss = useCallback(() => {
    setDone(false);
    setInstance((value) => value + 1);
    dispatch(dismissRoulette());
  }, [dispatch]);

  const handleClick = useCallback(() => {
    if (!done && !ownLethal) dispatch(requestSkip());
  }, [done, ownLethal, dispatch]);

  if (!current || hidden) return null;

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && done) handleDismiss();
      }}
    >
      <DialogContent
        {...NO_DESCRIPTION}
        className="max-w-md"
        onClick={handleClick}
        onPointerDownOutside={(event) => {
          if (!done) event.preventDefault();
        }}
        onEscapeKeyDown={(event) => {
          if (!done) {
            event.preventDefault();
            if (!ownLethal) dispatch(requestSkip());
          }
        }}
      >
        <DialogHeader>
          <DialogTitle className="text-center">
            <LabelParts className="justify-center">
              {current.roller_name}
              {current.title}
            </LabelParts>
          </DialogTitle>
        </DialogHeader>

        <WheelBody
          key={instance}
          payload={current}
          ownLethal={ownLethal}
          skipRequested={skipRequested}
          onStageChange={setDone}
        />

        {!done && !ownLethal && (
          <p className="text-center text-xs text-muted-foreground">Click to skip</p>
        )}
      </DialogContent>
    </Dialog>
  );
}
