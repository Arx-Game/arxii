import { useEffect, useState } from 'react';
import { useRostersQuery, useRosterEntriesQuery } from '../queries';
import type { RosterEntryData } from '../types';
import { CreationProvenanceBadge } from '../components/CreationProvenanceBadge';
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs';
import {
  Table,
  TableHeader,
  TableBody,
  TableRow,
  TableHead,
  TableCell,
} from '@/components/ui/table';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { CharacterAvatarLink, CharacterLink } from '@/components/character';
import {
  Select,
  SelectTrigger,
  SelectValue,
  SelectContent,
  SelectItem,
} from '@/components/ui/select';
import { Gender, GENDER_LABELS } from '@/world/character_sheets/types';
import { useDebouncedValue } from '@/hooks/useDebouncedValue';
import { Link, useSearchParams } from 'react-router-dom';
import { useAccount } from '@/store/hooks';
import { useRealms } from '@/realms/queries';
import { usePageBackgrounds, pageBackgroundStyle } from '@/hooks/usePageBackgrounds';
import { useCGExplanations } from '@/character-creation/queries';

export function RosterListPage() {
  const { data: backgrounds } = usePageBackgrounds();
  const { data: rosters, isLoading: rostersLoading } = useRostersQuery();
  const account = useAccount();
  const { data: copy } = useCGExplanations();
  const [activeRoster, setActiveRoster] = useState<string>('');
  const [page, setPage] = useState(1);
  const [name, setName] = useState('');
  const [charClass, setCharClass] = useState('');
  const [gender, setGender] = useState<Gender | undefined>(undefined);
  // Realm filter (#3725): a slug in the URL (`/roster?realm=umbros`), the way a realm
  // page's Characters section hands off to the roster; the select changes the URL.
  const [searchParams, setSearchParams] = useSearchParams();
  const realm = searchParams.get('realm') ?? undefined;
  const { data: realms } = useRealms();

  const debouncedName = useDebouncedValue(name);
  const debouncedClass = useDebouncedValue(charClass);

  useEffect(() => {
    if (rosters && !activeRoster && rosters[0]) {
      setActiveRoster(String(rosters[0].id));
    }
  }, [rosters, activeRoster]);
  useEffect(() => {
    setPage(1);
  }, [debouncedName, debouncedClass, gender, realm]);

  const { data: entryPage, isLoading: entriesLoading } = useRosterEntriesQuery(
    activeRoster ? Number(activeRoster) : undefined,
    page,
    {
      name: debouncedName,
      char_class: debouncedClass,
      gender,
      realm,
    }
  );

  if (rostersLoading) return <p className="p-4">Loading...</p>;
  if (!rosters || rosters.length === 0) return <p className="p-4">No rosters found.</p>;

  return (
    <div
      className="container mx-auto space-y-4 p-4"
      style={pageBackgroundStyle(backgrounds, 'roster', 'Roster')}
    >
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold">Roster</h1>
        {account?.can_create_characters && (
          <Button asChild>
            <Link to="/characters/create">Create a character</Link>
          </Button>
        )}
      </div>
      {copy?.roster_lore_intro && (
        <p className="text-sm text-muted-foreground">{copy.roster_lore_intro}</p>
      )}
      <Tabs
        value={activeRoster}
        onValueChange={(v: string) => {
          setActiveRoster(v);
          setPage(1);
        }}
      >
        <TabsList>
          {rosters.map((r) => (
            <TabsTrigger key={r.id} value={String(r.id)}>
              {r.name}
            </TabsTrigger>
          ))}
        </TabsList>
        {rosters.map((r) => (
          <TabsContent key={r.id} value={String(r.id)}>
            <div className="mb-4 grid grid-cols-2 gap-2 sm:flex">
              <Input placeholder="Name" value={name} onChange={(e) => setName(e.target.value)} />
              <Input
                placeholder="Class"
                value={charClass}
                onChange={(e) => setCharClass(e.target.value)}
              />
              <Select
                value={gender ?? '__any__'}
                onValueChange={(v) => setGender(v === '__any__' ? undefined : (v as Gender))}
              >
                <SelectTrigger className="w-full">
                  <SelectValue placeholder="Gender" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="__any__">Any</SelectItem>
                  {Object.entries(GENDER_LABELS).map(([value, label]) => (
                    <SelectItem key={value} value={value}>
                      {label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <Select
                value={realm ?? '__any__'}
                onValueChange={(v) =>
                  setSearchParams(v === '__any__' ? {} : { realm: v }, { replace: true })
                }
              >
                <SelectTrigger className="w-full" aria-label="Realm">
                  <SelectValue placeholder="Realm" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="__any__">Any realm</SelectItem>
                  {realms?.map((r) => (
                    <SelectItem key={r.slug} value={r.slug}>
                      {r.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Portrait</TableHead>
                  <TableHead>Name</TableHead>
                  <TableHead>Gender</TableHead>
                  <TableHead>Class</TableHead>
                  <TableHead>Level</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {entriesLoading ? (
                  <TableRow>
                    <TableCell colSpan={5}>Loading...</TableCell>
                  </TableRow>
                ) : (
                  entryPage?.results?.map((entry: RosterEntryData) => (
                    <TableRow key={entry.id}>
                      <TableCell>
                        <CharacterAvatarLink
                          id={entry.id}
                          name={entry.character.name}
                          avatarUrl={entry.profile_picture_url ?? undefined}
                          className="h-16 w-16"
                          fallback=""
                        />
                      </TableCell>
                      <TableCell>
                        <div className="flex flex-col items-start gap-1">
                          <CharacterLink id={entry.id} className="underline">
                            {entry.character.name}
                          </CharacterLink>
                          <CreationProvenanceBadge
                            provenance={entry.creation_provenance}
                            display={entry.creation_provenance_display}
                            tableName={entry.created_for_table_name}
                          />
                        </div>
                      </TableCell>
                      <TableCell>{entry.character.gender ?? '-'}</TableCell>
                      <TableCell>{entry.character.char_class ?? '-'}</TableCell>
                      <TableCell>{entry.character.level ?? '-'}</TableCell>
                    </TableRow>
                  ))
                )}
              </TableBody>
            </Table>
            <div className="mt-4 flex justify-between">
              <Button
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                disabled={!entryPage?.previous}
              >
                Previous
              </Button>
              <Button onClick={() => setPage((p) => p + 1)} disabled={!entryPage?.next}>
                Next
              </Button>
            </div>
          </TabsContent>
        ))}
      </Tabs>
    </div>
  );
}
