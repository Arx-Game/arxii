import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { ChevronDown, Lock } from 'lucide-react';

/** Somebody in the room a whisper can go to, by the face they show. */
export interface WhisperTarget {
  name: string;
  personaId: number;
}

interface ModeSelectorProps {
  currentMode: string;
  onModeChange: (mode: string, whisperTo?: WhisperTarget) => void;
  isAtPlace: boolean;
  /**
   * #2165: audience is fixed by the active conversation tab — renders a
   * static label, no dropdown.
   */
  locked?: boolean;
  /** Staff see a Commands entry after a rule (#3857): every line in it goes to the server as typed. */
  staff?: boolean;
  /** Who is here to whisper to (#6054): Whisper opens this list, and is off with nobody in it. */
  whisperTargets?: WhisperTarget[];
  /** Who the current whisper goes to, named on the button. */
  whisperingTo?: string;
}

export const COMMANDS_MODE = 'commands';

const COMMUNICATION_MODES = [
  { key: 'pose', label: 'Pose' },
  { key: 'say', label: 'Say' },
  { key: 'emit', label: 'Emit' },
  { key: 'whisper', label: 'Whisper' },
  // TODO: add shout when CmdShout is implemented
  { key: 'tt', label: 'Tabletalk' },
] as const;

export function ModeSelector({
  currentMode,
  onModeChange,
  isAtPlace,
  locked,
  staff = false,
  whisperTargets = [],
  whisperingTo,
}: ModeSelectorProps) {
  const modeLabel =
    currentMode === COMMANDS_MODE
      ? 'Commands'
      : (COMMUNICATION_MODES.find((m) => m.key === currentMode)?.label ?? currentMode);
  const currentLabel = whisperingTo ? `${modeLabel} to ${whisperingTo}` : modeLabel;

  const visibleModes = isAtPlace
    ? COMMUNICATION_MODES
    : COMMUNICATION_MODES.filter((m) => m.key !== 'tt');

  if (locked) {
    return (
      <span
        title="Locked to this tab"
        className="flex items-center gap-0.5 whitespace-nowrap rounded-sm px-2 py-0.5 text-xs font-medium text-muted-foreground"
      >
        <Lock className="h-3 w-3" />
        {currentLabel}
      </span>
    );
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          className="flex items-center gap-0.5 whitespace-nowrap rounded-sm px-2 py-0.5 text-xs font-medium text-muted-foreground hover:bg-accent hover:text-accent-foreground"
        >
          <ChevronDown className="h-3 w-3" />
          {currentLabel}
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="min-w-[8rem]">
        {visibleModes.map((mode) =>
          mode.key === 'whisper' && whisperTargets.length > 0 ? (
            <DropdownMenuSub key={mode.key}>
              <DropdownMenuSubTrigger>{mode.label}</DropdownMenuSubTrigger>
              <DropdownMenuSubContent className="max-h-64 overflow-y-auto">
                {whisperTargets.map((person) => (
                  <DropdownMenuItem
                    key={person.personaId}
                    onSelect={() => onModeChange(mode.key, person)}
                  >
                    {person.name}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuSubContent>
            </DropdownMenuSub>
          ) : (
            <DropdownMenuItem
              key={mode.key}
              disabled={mode.key === 'whisper'}
              onSelect={() => onModeChange(mode.key)}
            >
              {mode.label}
            </DropdownMenuItem>
          )
        )}
        {staff && (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={() => onModeChange(COMMANDS_MODE)}>
              Commands
            </DropdownMenuItem>
          </>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
