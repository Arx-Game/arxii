import * as React from 'react';
import * as HoverCardPrimitive from '@radix-ui/react-hover-card';

import { cn } from '@/lib/utils';

const HoverCard = HoverCardPrimitive.Root;

/**
 * A press focuses a trigger the mouse is already on, and Radix starts a second opening
 * timer without stopping the first, which then outlives the page. So focus that arrives
 * under the mouse starts none. Focus that moves inside the trigger still reaches Radix,
 * which needs it to keep the card open.
 */
const HoverCardTrigger = React.forwardRef<
  React.ElementRef<typeof HoverCardPrimitive.Trigger>,
  React.ComponentPropsWithoutRef<typeof HoverCardPrimitive.Trigger>
>(({ onPointerEnter, onPointerLeave, onFocus, ...props }, ref) => {
  const hovered = React.useRef(false);
  return (
    <HoverCardPrimitive.Trigger
      ref={ref}
      onPointerEnter={(event) => {
        hovered.current = event.pointerType !== 'touch';
        onPointerEnter?.(event);
      }}
      onPointerLeave={(event) => {
        hovered.current = false;
        onPointerLeave?.(event);
      }}
      onFocus={(event) => {
        onFocus?.(event);
        // Radix skips its own opening for an event that is already handled.
        const movedWithin = event.currentTarget.contains(event.relatedTarget as Node | null);
        if (hovered.current && !movedWithin) event.preventDefault();
      }}
      {...props}
    />
  );
});
HoverCardTrigger.displayName = HoverCardPrimitive.Trigger.displayName;

const HoverCardContent = React.forwardRef<
  React.ElementRef<typeof HoverCardPrimitive.Content>,
  React.ComponentPropsWithoutRef<typeof HoverCardPrimitive.Content>
>(({ className, align = 'center', sideOffset = 4, ...props }, ref) => (
  <HoverCardPrimitive.Content
    ref={ref}
    align={align}
    sideOffset={sideOffset}
    className={cn(
      'z-50 w-64 origin-[--radix-hover-card-content-transform-origin] rounded-md border bg-popover p-4 text-popover-foreground shadow-md outline-none data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 data-[state=closed]:zoom-out-95 data-[state=open]:zoom-in-95 data-[side=bottom]:slide-in-from-top-2 data-[side=left]:slide-in-from-right-2 data-[side=right]:slide-in-from-left-2 data-[side=top]:slide-in-from-bottom-2',
      className
    )}
    {...props}
  />
));
HoverCardContent.displayName = HoverCardPrimitive.Content.displayName;

export { HoverCard, HoverCardTrigger, HoverCardContent };
