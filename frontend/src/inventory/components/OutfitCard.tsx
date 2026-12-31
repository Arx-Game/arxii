/**
 * OutfitCard — saved-outfit summary tile.
 *
 * Layout:
 *
 *   ┌──────────────────────────────────────┐
 *   │  Name                            ⋯   │   font-bold + kebab DropdownMenu
 *   │  ───────────────────────────────     │   <Separator>
 *   │  ┌──┐ ┌──┐ ┌──┐ ┌──┐ ┌──┐  +N        │   up to 5 thumbs + overflow chip
 *   │  └──┘ └──┘ └──┘ └──┘ └──┘            │
 *   │                                      │
 *   │  Accents   quite menacing            │
 *   │  Symbols   Raven                     │
 *   │  Threads   Night's Wing 12           │
 *   │                                      │
 *   │  [   Wear   ]    [ Edit ]            │
 *   └──────────────────────────────────────┘
 *
 * Hover lifts via framer-motion (1.0 → 1.01 scale + shadow ramp, 200ms).
 */

import { Fragment } from 'react';
import { motion } from 'framer-motion';
import { MoreVertical, Pencil, Shirt, Star, Trash2 } from 'lucide-react';
import { LabelParts } from '@/components/LabelParts';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Separator } from '@/components/ui/separator';
import { cn } from '@/lib/utils';
import type { Outfit, OutfitSlot } from '../types';

interface OutfitCardProps {
  outfit: Outfit;
  onWear?: (outfitId: number) => void;
  onEdit?: (outfitId: number) => void;
  onDelete?: (outfitId: number) => void;
  /** Start staking cachet on this outfit at each entrance, or stop. */
  onShowcase?: (outfitId: number, on: boolean) => void;
  onItemClick?: (itemId: number) => void;
  className?: string;
}

const MAX_VISIBLE_THUMBS = 5;

export function OutfitCard({
  outfit,
  onWear,
  onEdit,
  onDelete,
  onShowcase,
  onItemClick,
  className,
}: OutfitCardProps) {
  const visibleSlots = outfit.slots.slice(0, MAX_VISIBLE_THUMBS);
  const overflow = Math.max(0, outfit.slots.length - MAX_VISIBLE_THUMBS);

  return (
    <motion.div
      whileHover={{ scale: 1.01 }}
      transition={{ duration: 0.2, ease: 'easeOut' }}
      className={cn(
        'group flex flex-col rounded-xl border bg-card text-card-foreground shadow-sm transition-shadow hover:shadow-md',
        className
      )}
    >
      <div className="flex items-start justify-between p-4 pb-2">
        <div className="min-w-0">
          <h3 className="truncate text-base font-bold">{outfit.name}</h3>
          <OutfitStanding outfit={outfit} />
        </div>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              variant="ghost"
              size="icon"
              className="-mr-2 -mt-1 h-7 w-7"
              aria-label="More options"
            >
              <MoreVertical className="h-4 w-4" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem onSelect={() => onEdit?.(outfit.id)}>
              <Pencil className="mr-2 h-4 w-4" /> Edit
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => onShowcase?.(outfit.id, !outfit.is_showcased)}>
              <Star className="mr-2 h-4 w-4" />
              {outfit.is_showcased ? 'Stop showcasing' : 'Showcase'}
            </DropdownMenuItem>
            <DropdownMenuItem
              onSelect={() => onDelete?.(outfit.id)}
              className="text-destructive focus:text-destructive"
            >
              <Trash2 className="mr-2 h-4 w-4" /> Delete
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      <Separator />

      <div className="flex-1 px-4 py-3">
        {visibleSlots.length === 0 ? (
          <p className="text-xs italic text-muted-foreground">No items in this outfit.</p>
        ) : (
          <div className="flex flex-wrap items-center gap-2">
            {visibleSlots.map((slot) => (
              <OutfitThumb
                key={slot.id}
                slot={slot}
                onClick={onItemClick ? () => onItemClick(slot.item_instance.id) : undefined}
              />
            ))}
            {overflow > 0 && (
              <span className="rounded-full bg-muted px-2 py-1 text-xs font-medium text-muted-foreground">
                +{overflow}
              </span>
            )}
          </div>
        )}
        <OutfitDetails outfit={outfit} />
      </div>

      <div className="flex items-center justify-end gap-2 px-4 pb-4">
        <Button size="sm" variant="outline" onClick={() => onEdit?.(outfit.id)}>
          Edit
        </Button>
        <Button size="sm" onClick={() => onWear?.(outfit.id)}>
          <Shirt className="mr-1.5 h-3.5 w-3.5" />
          Wear
        </Button>
      </div>
    </motion.div>
  );
}

/** What the outfit has gathered, and whether it is on or being showcased (#6160). */
function OutfitStanding({ outfit }: { outfit: Outfit }) {
  const facts = [
    outfit.is_worn ? 'Worn' : null,
    outfit.is_showcased ? 'Showcased' : null,
    outfit.acclaim > 0 ? `Acclaim ${outfit.acclaim}` : null,
    outfit.accent_bonus > 0 ? `+${outfit.accent_bonus} to each accent` : null,
    outfit.last_showcased ? `Last showcased ${outfit.last_showcased}` : null,
  ].filter(Boolean);
  if (facts.length === 0) return null;
  return (
    <p className="text-xs text-muted-foreground" data-testid="outfit-standing">
      <LabelParts>{facts}</LabelParts>
    </p>
  );
}

/** The strongest of each accent on its pieces, the symbols on them, and the threads to those. */
function OutfitDetails({ outfit }: { outfit: Outfit }) {
  const accents = new Map<number, Outfit['slots'][number]['item_instance']['accents'][number]>();
  for (const accent of outfit.slots.flatMap((slot) => slot.item_instance.accents)) {
    const best = accents.get(accent.target);
    if (!best || accent.level > best.level) accents.set(accent.target, accent);
  }
  const rows: [string, string[]][] = [
    ['Accents', [...accents.values()].map((each) => `${each.adverb} ${each.adjective}`)],
    ['Symbols', outfit.symbols],
    ['Threads', outfit.threads.map((thread) => `${thread.name} ${thread.level}`)],
  ];
  const filled = rows.filter(([, values]) => values.length > 0);
  if (filled.length === 0) return null;
  return (
    <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
      {filled.map(([label, values]) => (
        <Fragment key={label}>
          <dt className="text-muted-foreground">{label}</dt>
          <dd>
            <LabelParts>{values}</LabelParts>
          </dd>
        </Fragment>
      ))}
    </dl>
  );
}

interface OutfitThumbProps {
  slot: OutfitSlot;
  onClick?: () => void;
}

function OutfitThumb({ slot, onClick }: OutfitThumbProps) {
  const item = slot.item_instance;
  const tierColor = item.quality_tier?.color_hex || '';
  const initial = item.display_name.trim().charAt(0).toUpperCase() || '?';
  const Tag: 'button' | 'div' = onClick ? 'button' : 'div';

  return (
    <Tag
      type={onClick ? 'button' : undefined}
      data-outfit-thumb
      onClick={onClick}
      style={tierColor ? { borderColor: tierColor } : undefined}
      title={item.display_name}
      className={cn(
        'flex h-10 w-10 items-center justify-center overflow-hidden rounded-md border-2 bg-muted text-muted-foreground',
        onClick && 'cursor-pointer transition-opacity hover:opacity-90'
      )}
      aria-label={item.display_name}
    >
      {item.display_image_url ? (
        <img
          src={item.display_image_url}
          alt={item.display_name}
          className="h-full w-full object-cover"
        />
      ) : (
        <span className="text-sm font-bold">{initial}</span>
      )}
    </Tag>
  );
}
