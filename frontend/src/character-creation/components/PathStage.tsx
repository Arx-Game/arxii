/**
 * Stage 5: Path (#3630).
 *
 * Paths as index entries: reading is free, and a path enters the draft only
 * when the player chooses it (never on hover, Decision 6). A path's authored
 * icon (staff-set on Path.icon_name) leads its entry name. The record rail
 * lists the choices made so far; it explains nothing (Decision 8).
 */

import {
  BookOpen,
  Crown,
  Eye,
  Flame,
  Heart,
  type LucideIcon,
  MessageCircle,
  Moon,
  Shield,
  Sparkles,
  Sun,
  Swords,
  TreePine,
  Wand2,
  Zap,
} from 'lucide-react';
import {
  ChapterLeaf,
  CodexLine,
  Entry,
  EntryDoors,
  EntryList,
  Marginalia,
  Note,
  Paragraphs,
  RecordRail,
  stageEyebrow,
} from '../folio';
import { useCGExplanations, usePathSkillSuggestions, usePaths, useUpdateDraft } from '../queries';
import type { CharacterDraft, Path } from '../types';
import { NOT_YET_IMPLEMENTED } from '../constants';
import { Stage, STAGE_LABELS } from '../types';
import { capitalize } from '../utils';
import { cgRecord } from '../cgRecord';

interface PathStageProps {
  draft: CharacterDraft;
}

/**
 * What a magic check on this Path rolls (#5394), read in the closed entry too: the
 * Path's statistic, then its skill. "The Path's stat should show on the Path card, with
 * no minimum" (owner, 2026-12-01), so no number stands beside either. A Path whose
 * statistic staff have not set shows the skill alone.
 */
function PathProfile({ path }: { path: Path }) {
  return (
    <>
      {path.stats.length > 0 && (
        <>
          <span className="profile-key">{path.stats.length > 1 ? 'Statistics' : 'Statistic'}</span>
          <span>{path.stats.map((stat) => capitalize(stat.name)).join(', ')}</span>
        </>
      )}
      {path.skill && (
        <>
          <span className="profile-key">Skill</span>
          <span>{path.skill.name}</span>
        </>
      )}
    </>
  );
}

// Map icon_name strings (from Django admin) to Lucide components.
// Staff can use these names in the Path.icon_name field.
const ICON_MAP: Record<string, LucideIcon> = {
  swords: Swords,
  eye: Eye,
  'message-circle': MessageCircle,
  'book-open': BookOpen,
  sparkles: Sparkles,
  shield: Shield,
  crown: Crown,
  flame: Flame,
  heart: Heart,
  moon: Moon,
  sun: Sun,
  'tree-pine': TreePine,
  wand2: Wand2,
  zap: Zap,
};

export function PathStage({ draft }: PathStageProps) {
  const { data: paths, isLoading, error } = usePaths(draft.selected_beginnings?.id);
  const { data: copy } = useCGExplanations();
  const updateDraft = useUpdateDraft();
  const record = cgRecord(draft);
  // The note promises skill suggestions, so it shows only when the chosen path has some
  // (#5206, call 14): production holds none yet, and the line returns once staff write them.
  const { data: suggestions } = usePathSkillSuggestions(draft.selected_path?.id);
  const hasSuggestions = (suggestions?.length ?? 0) > 0;

  const choose = (path: Path | null) => {
    updateDraft.mutate({
      draftId: draft.id,
      data: { selected_path_id: path?.id ?? null },
    });
  };

  if (isLoading)
    return (
      <p className="ledger-line" aria-busy="true">
        Loading paths…
      </p>
    );
  if (error) return <p className="ledger-line">The paths could not be read. Try again.</p>;

  const rail = (
    <>
      <RecordRail
        rows={[...record.head, record.points]}
        ledger={stageEyebrow(draft.current_stage)}
      />
      {hasSuggestions && (
        <Marginalia id="note-path">
          {/* PLACEHOLDER: Apostate rewrite */}
          {/* The stage is named, not "the stage that follows": the magic stage follows Path,
              and skills are two stages on (#5331). */}
          <Note lead="Paths">
            set starting skill suggestions; you freely allocate skills on{' '}
            {STAGE_LABELS[Stage.ATTRIBUTES]}.
          </Note>
        </Marginalia>
      )}
    </>
  );

  return (
    <ChapterLeaf
      stage={Stage.PATH}
      titleKey="path_heading"
      title={copy?.path_heading ?? 'Choose Your Path'}
      intro={copy?.path_intro}
      introKey="path_intro"
      aside={rail}
    >
      {copy?.path_lore_durance && (
        <div className="leaf-body">
          <p>{copy.path_lore_durance}</p>
        </div>
      )}
      <EntryList label="Paths">
        {paths?.map((p) => {
          const Icon = ICON_MAP[p.icon_name.toLowerCase()] ?? Sparkles;
          const isChosen = draft.selected_path?.id === p.id;
          return (
            <Entry
              key={p.id}
              name={p.name}
              lead={<Icon />}
              tag={p.aspects.join(' · ') || 'Path'}
              tags={p.not_yet_implemented ? [NOT_YET_IMPLEMENTED] : undefined}
              chosen={isChosen}
              open={isChosen || paths?.length === 1}
              onChoose={() => choose(p)}
              onSetAside={() => choose(null)}
              // Nothing is drawn for a Path with neither: no "none set" line.
              profile={p.stats.length > 0 || p.skill ? <PathProfile path={p} /> : undefined}
            >
              <Paragraphs text={p.description} />
              {p.skill_suggestions && p.skill_suggestions.length > 0 && (
                <p className="ledger-line">
                  Suggested skills: {p.skill_suggestions.map((s) => s.skill_name).join(', ')}
                </p>
              )}
              <CodexLine entryId={p.codex_entry_ids?.[0]} name={p.name} />
              <EntryDoors
                chooseLabel={`Select ${p.name}`}
                onChoose={() => choose(p)}
                chosen={isChosen}
                onSetAside={() => choose(null)}
              />
            </Entry>
          );
        })}
      </EntryList>
    </ChapterLeaf>
  );
}
