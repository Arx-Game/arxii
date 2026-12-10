/**
 * CallOnFavor (#4333) — the Call on favor control beside a check.
 *
 * Before a check (a mission option, a scene check, a scene action) a character may call on a
 * being they have favor with. The picker shows, per being, how hard the invocation check is
 * for them as a difficulty word and what eased it, the bonus each result gives the check, and
 * their uses left this week; a being they cannot call on is listed greyed with the reason. The
 * player may add one line of how it shows, which the room sees (a secret faith's room line
 * names no being and drops it).
 *
 * The choice is held by the caller and sent with the check; nothing rolls here. Once chosen,
 * the control reads "Invoke Ombrin before you roll." and the difficulty word, with a way to take it back.
 */

import { Check } from 'lucide-react';
import { useMemo, useState } from 'react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  NO_DESCRIPTION,
} from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { Textarea } from '@/components/ui/textarea';
import { CheckCard } from '@/checks/CheckCard';
import { DifficultyWord } from '@/checks/DifficultyWord';
import { useInvocationOptions } from '../queries';
import { bonusLine } from '../invocationText';
import type { InvocationChoice, WornMeaning, WornPiece } from '../types';

/** The line a player may attach is one line, matching the server's limit. */
const LINE_MAX_LENGTH = 200;

interface CallOnFavorProps {
  /** The choice already made for this check, or null. */
  value: InvocationChoice | null;
  onChange: (choice: InvocationChoice | null) => void;
  /** The acting character's roster entry; omitted, this tab's browsing identity. */
  entryId?: number | null;
  disabled?: boolean;
  /**
   * Render the picker in place rather than in a dialog: for a host that is itself a popover,
   * where a dialog would close it.
   */
  inline?: boolean;
}

/**
 * The worn pieces carrying a facet the selected being favors (#4520): each piece and what it
 * means to the wearer, a piece that counts marked with a check. A bought piece with no history
 * is listed as such. No ease or difficulty points are shown (#5373).
 */
/** The badge that says why a piece counts: its favored facet, or a keepsake or Relic of the being. */
function sourceBadge(piece: WornPiece, beingName: string): string {
  if (piece.source === 'keepsake') return `keepsake of ${beingName}`;
  if (piece.source === 'relic') return `relic of ${beingName}`;
  return `${piece.facet_name}, favored`;
}

function WornPieces({ worn, beingName }: { worn: WornMeaning; beingName: string }) {
  if (worn.pieces.length === 0) return null;
  const carried = worn.pieces.some((piece) => piece.source !== 'worn');
  return (
    <div className="space-y-1" data-testid="invocation-worn">
      <Label>
        {carried
          ? `What you wear or carry for ${beingName}`
          : `What you wear that ${beingName} favors`}
      </Label>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead>
            <tr className="text-xs text-muted-foreground">
              <th className="py-0.5 pr-2 font-normal">{carried ? 'Piece' : 'Worn piece'}</th>
              <th className="py-0.5 font-normal">What it means</th>
            </tr>
          </thead>
          <tbody>
            {worn.pieces.map((piece) => (
              <tr
                key={`${piece.source}-${piece.item_name}-${piece.facet_name}`}
                className="border-t border-dotted align-top"
                data-testid="invocation-worn-piece"
              >
                <td className="py-1 pr-2">
                  <span className="inline-flex items-center gap-1">
                    {piece.counted ? (
                      <Check
                        role="img"
                        aria-label="Counts"
                        className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400"
                      />
                    ) : null}
                    {piece.item_name}
                  </span>
                </td>
                <td className="py-1">
                  <span className="flex flex-wrap gap-1">
                    {piece.signals.length === 0 ? (
                      <Badge variant="outline" className="opacity-60">
                        bought; no history beyond holding it
                      </Badge>
                    ) : (
                      piece.signals.map((signal) => (
                        <Badge key={signal.kind} variant="secondary">
                          {signal.kind_name.toLowerCase()}
                          {signal.detail ? `, ${signal.detail}` : ''}
                        </Badge>
                      ))
                    )}
                    <Badge variant="outline">{sourceBadge(piece, beingName)}</Badge>
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-muted-foreground" data-testid="invocation-worn-note">
        Up to {worn.items_counted_max} worn pieces count.
        {worn.earning_percent
          ? ` Earning rate with ${beingName} while you wear these: 100% + ${worn.earning_percent}%.`
          : ''}
      </p>
    </div>
  );
}

function InvocationDifficulty({
  selected,
}: {
  selected: NonNullable<ReturnType<typeof useInvocationOptions>['data']>['beings'][number] | null;
}) {
  return selected?.check_card ? (
    <div className="space-y-2" data-testid="invocation-difficulty">
      <CheckCard card={selected.check_card} />
      {selected.eased_by.length > 0 ? (
        <div className="space-y-1 text-sm" data-testid="invocation-eased-by">
          <div>What eases this roll</div>
          {selected.eased_by.map((ease) => (
            <div
              key={ease.label}
              data-testid="invocation-ease"
              className="flex justify-between gap-3"
            >
              <span>{ease.label}</span>
              {ease.size === '' ? null : (
                <span className="font-semibold text-emerald-700 dark:text-emerald-300">
                  {ease.size} bonus
                </span>
              )}
            </div>
          ))}
        </div>
      ) : null}
    </div>
  ) : null;
}

function CallOnFavorPicker({
  entryId,
  onConfirm,
  onClose,
}: {
  entryId?: number | null;
  onConfirm: (choice: InvocationChoice) => void;
  onClose: () => void;
}) {
  const { data, isLoading, error } = useInvocationOptions({ entryId });
  const beings = useMemo(() => data?.beings ?? [], [data]);
  const invocable = beings.filter((option) => option.can_invoke);
  const [selectedId, setSelectedId] = useState<string>('');
  const [line, setLine] = useState('');
  const selected =
    invocable.find((option) => String(option.being_id) === selectedId) ?? invocable[0] ?? null;
  const perWeek = invocable[0]?.uses_per_week ?? beings[0]?.uses_per_week;

  function confirm() {
    if (!selected?.check_card) return;
    onConfirm({
      beingId: selected.being_id,
      beingName: selected.being_name,
      difficultyWord: selected.check_card.difficulty_word,
      rankGap: selected.check_card.rank_gap,
      line: line.trim(),
    });
    onClose();
  }

  return (
    <div className="space-y-4" data-testid="call-on-favor-picker">
      {isLoading ? <p className="text-sm text-muted-foreground">…</p> : null}
      {error ? <p className="text-sm text-destructive">{(error as Error).message}</p> : null}
      {data && beings.length === 0 ? (
        <p className="text-sm text-muted-foreground" data-testid="invocation-none">
          You have no favor with any being to call on.
        </p>
      ) : null}
      {beings.length > 0 ? (
        <>
          <div className="space-y-2">
            <Label>Being</Label>
            <RadioGroup
              value={selected ? String(selected.being_id) : ''}
              onValueChange={setSelectedId}
              data-testid="invocation-beings"
            >
              {beings.map((option) =>
                option.can_invoke && option.check_card ? (
                  <label
                    key={option.being_id}
                    className="flex flex-wrap items-center gap-2 text-sm"
                    data-testid="invocation-being"
                  >
                    <RadioGroupItem value={String(option.being_id)} />
                    <span className="font-semibold">{option.being_name}</span>
                    {option.check_card.difficulty_word !== null ? (
                      <DifficultyWord
                        word={option.check_card.difficulty_word}
                        gap={option.check_card.rank_gap}
                      />
                    ) : null}
                    <span className="text-xs text-muted-foreground">
                      {option.uses_left} of {option.uses_per_week} left this week
                    </span>
                  </label>
                ) : (
                  <div
                    key={option.being_id}
                    className="rounded border px-2 py-1 text-xs text-muted-foreground opacity-60"
                    data-testid="invocation-being-refused"
                  >
                    {option.being_name}: {option.refusal}
                  </div>
                )
              )}
            </RadioGroup>
          </div>
          <InvocationDifficulty selected={selected} />
          {selected?.worn ? (
            <WornPieces worn={selected.worn} beingName={selected.being_name} />
          ) : null}
          <div className="space-y-1">
            <Label>Bonus to the next check for each result</Label>
            <p className="text-sm" data-testid="invocation-bonuses">
              {bonusLine(data?.bonuses ?? [])}
            </p>
          </div>
          <div className="space-y-1">
            <Label htmlFor="invocation-line">
              How it shows{' '}
              <span className="font-normal text-muted-foreground">(optional, one line)</span>
            </Label>
            <Textarea
              id="invocation-line"
              value={line}
              onChange={(event) => setLine(event.target.value.replace(/\n/g, ' '))}
              maxLength={LINE_MAX_LENGTH}
              rows={2}
              data-testid="invocation-line"
            />
          </div>
          {perWeek ? (
            <p className="text-xs text-muted-foreground">
              <span className="font-semibold">Rules:</span> favor is not spent. A failed invocation
              still uses one of this week&apos;s {perWeek}. One being per check.
            </p>
          ) : null}
        </>
      ) : null}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" size="sm" onClick={onClose}>
          Close
        </Button>
        <Button
          type="button"
          size="sm"
          onClick={confirm}
          disabled={!selected}
          data-testid="invocation-confirm"
        >
          {selected ? `Call on ${selected.being_name}` : 'Call on favor'}
        </Button>
      </div>
    </div>
  );
}

/**
 * The control itself: a "Call on favor" button, or, once chosen, what will be invoked with a
 * button to take it back.
 */
export function CallOnFavor({
  value,
  onChange,
  entryId,
  disabled,
  inline = false,
}: CallOnFavorProps) {
  const [open, setOpen] = useState(false);
  const picker = open ? (
    <CallOnFavorPicker entryId={entryId} onConfirm={onChange} onClose={() => setOpen(false)} />
  ) : null;
  return (
    <>
      {value ? (
        <span className="inline-flex items-center gap-2 text-xs" data-testid="invocation-chosen">
          <span className="text-muted-foreground">Invoke {value.beingName} before you roll.</span>
          {value.difficultyWord !== null ? (
            <DifficultyWord word={value.difficultyWord} gap={value.rankGap} />
          ) : null}
          <Button
            type="button"
            size="sm"
            variant="ghost"
            className="h-6 px-2 text-xs"
            onClick={() => onChange(null)}
            disabled={disabled}
            data-testid="invocation-clear"
          >
            Don&apos;t call
          </Button>
        </span>
      ) : (
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="h-7 text-xs"
          onClick={() => setOpen((was) => !was)}
          disabled={disabled}
          data-testid="call-on-favor"
        >
          Call on favor
        </Button>
      )}
      {inline ? (
        picker && <div className="w-full rounded border p-3">{picker}</div>
      ) : (
        <Dialog open={open} onOpenChange={setOpen}>
          <DialogContent
            className="max-w-lg"
            {...NO_DESCRIPTION}
            data-testid="call-on-favor-dialog"
          >
            <DialogHeader>
              <DialogTitle>Call on favor</DialogTitle>
            </DialogHeader>
            {picker}
          </DialogContent>
        </Dialog>
      )}
    </>
  );
}
