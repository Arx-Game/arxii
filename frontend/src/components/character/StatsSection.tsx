import { Fragment } from 'react';
import type { CharacterData } from '@/roster/types';

interface StatsSectionProps {
  age?: CharacterData['age'];
  birthday?: CharacterData['birthday'];
  gender?: CharacterData['gender'];
  race?: CharacterData['race'];
  charClass?: CharacterData['char_class'];
  level?: CharacterData['level'];
  concept?: CharacterData['concept'];
  family?: CharacterData['family'];
  vocation?: CharacterData['vocation'];
  socialRank?: CharacterData['social_rank'];
}

export function StatsSection({
  age,
  birthday,
  gender,
  race,
  charClass,
  level,
  concept,
  family,
  vocation,
  socialRank,
}: StatsSectionProps) {
  const subraceSuffix = race?.subrace ? ` (${race.subrace.name})` : '';
  const rows = [
    ['Age', age],
    ['Birthday', birthday],
    ['Gender', gender],
    ['Race', race?.race?.name && `${race.race.name}${subraceSuffix}`],
    ['Class', charClass],
    ['Level', level],
    ['Concept', concept],
    ['Family', family],
    ['Vocation', vocation],
    ['Social Rank', socialRank],
  ].filter(([, value]) => value !== null && value !== undefined && value !== '');

  return (
    <section>
      <h3 className="text-xl font-semibold">Stats</h3>
      <dl className="grid grid-cols-2 gap-x-2">
        {rows.map(([label, value]) => (
          <Fragment key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </Fragment>
        ))}
      </dl>
    </section>
  );
}
