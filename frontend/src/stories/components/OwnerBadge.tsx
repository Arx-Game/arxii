/**
 * Owner badge for story owner values (UNASSIGNED / CHARACTER / GROUP / GLOBAL).
 * Matches the player-facing copy from the plan. UNASSIGNED is a first-class
 * owner: stories start unassigned until OwnerAssignDialog lifts them out, so
 * the badge must render it (muted/neutral styling).
 */

import { Badge } from '@/components/ui/badge';
import { cn } from '@/lib/utils';
import type { StoryOwner } from '../types';

const OWNER_LABELS: Record<StoryOwner, string> = {
  unassigned: 'Unassigned',
  character: 'Personal',
  group: 'Group',
  global: 'Global',
};

const OWNER_CLASSES: Record<StoryOwner, string> = {
  unassigned: 'bg-muted text-muted-foreground border-transparent',
  character: 'bg-indigo-600 text-white border-transparent',
  group: 'bg-teal-600 text-white border-transparent',
  global: 'bg-orange-600 text-white border-transparent',
};

interface OwnerBadgeProps {
  owner: StoryOwner;
  className?: string;
}

export function OwnerBadge({ owner, className }: OwnerBadgeProps) {
  return <Badge className={cn(OWNER_CLASSES[owner], className)}>{OWNER_LABELS[owner]}</Badge>;
}
