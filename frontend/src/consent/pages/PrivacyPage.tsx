import { useRef, useState } from 'react';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Switch } from '@/components/ui/switch';
import { Skeleton } from '@/components/ui/skeleton';
import { Label } from '@/components/ui/label';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import MyTenureSelect from '@/components/MyTenureSelect';
import { CategoryConsentRow } from '../components/CategoryConsentRow';
import {
  useConsentCategories,
  useConsentModes,
  useConsentPreference,
  useCreatePreference,
  useUpdatePreference,
  useCategoryRules,
} from '../queries';
import { flattenCategoryTree } from '../categoryTree';
import type { SocialConsentCategory, SocialConsentCategoryRule } from '../types';

// ---------------------------------------------------------------------------
// Inner — renders once a tenureId is selected
// ---------------------------------------------------------------------------

interface ConsentPanelProps {
  tenureId: number;
}

function ConsentPanel({ tenureId }: ConsentPanelProps) {
  const {
    data: preference,
    isLoading: prefLoading,
    refetch: refetchPreference,
  } = useConsentPreference(tenureId);
  const { data: categories, isLoading: catLoading } = useConsentCategories();
  const { data: rulesData, isLoading: rulesLoading } = useCategoryRules(tenureId);
  const { data: modes } = useConsentModes();

  const createPreference = useCreatePreference();
  const updatePreference = useUpdatePreference();

  // -------------------------------------------------------------------------
  // Ensure a persisted preference row exists before mutating
  // -------------------------------------------------------------------------

  // Changes made before the first save finishes share it, so one row is made.
  const firstSave = useRef<Promise<number> | null>(null);
  // A player with no row has no rules: keep the rows on screen while the new row's load.
  const hadNoRow = useRef(false);
  if (preference && !preference.id) {
    hadNoRow.current = true;
  }

  async function savedOrNewPreference(): Promise<number> {
    // A list change, telnet or another tab may have made the row since the page read it.
    const saved = (await refetchPreference()).data?.id;
    if (saved) {
      return saved;
    }
    const created = await createPreference.mutateAsync({ tenure: tenureId });
    return created.id;
  }

  function ensurePreference(): Promise<number> {
    if (preference?.id) {
      return Promise.resolve(preference.id);
    }
    firstSave.current ??= savedOrNewPreference().catch((error: unknown) => {
      firstSave.current = null;
      throw error;
    });
    return firstSave.current;
  }

  async function handleSwitchChange(checked: boolean) {
    const id = await ensurePreference();
    updatePreference.mutate({ id, body: { allow_social_actions: checked } });
  }

  // -------------------------------------------------------------------------
  // Loading states
  // -------------------------------------------------------------------------

  if (prefLoading || catLoading) {
    return (
      <div className="mt-4 space-y-4">
        <Skeleton className="h-10 w-full" />
        <Skeleton className="h-10 w-full" />
        <Skeleton className="h-10 w-full" />
      </div>
    );
  }

  const allowSocial = preference?.allow_social_actions ?? true;
  const allCategories = categories?.results ?? [];
  const rules = rulesData?.results ?? [];

  // Lookups shared by every row: the category tree, this player's rules by category, and the
  // per-mode guidance copy. Rows resolve their inherited mode by walking these (#2170).
  const categoriesById = new Map<number, SocialConsentCategory>(
    allCategories.map((c) => [c.id, c])
  );
  const ruleByCategoryId = new Map<number, SocialConsentCategoryRule>(
    rules.map((r) => [r.category, r])
  );
  const guidanceByMode = new Map<string, string>((modes ?? []).map((m) => [m.value, m.guidance]));
  const orderedTree = flattenCategoryTree(allCategories);

  return (
    <div className="mt-4 space-y-4">
      {/* Master switch */}
      <Card>
        <CardHeader>
          <CardTitle>Social targeting</CardTitle>
        </CardHeader>
        <CardContent>
          <div className="flex items-center justify-between">
            <Label htmlFor="allow-social">Pause all social targeting</Label>
            <Switch
              id="allow-social"
              checked={!allowSocial}
              onCheckedChange={(checked) => handleSwitchChange(!checked)}
              disabled={createPreference.isPending || updatePreference.isPending}
            />
          </div>
        </CardContent>
      </Card>

      {/* Per-category rules: with no saved row, each shows the category's own default */}
      {allCategories.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Category permissions</CardTitle>
          </CardHeader>
          <CardContent className="space-y-6">
            {rulesLoading && !hadNoRow.current ? (
              <>
                <Skeleton className="h-10 w-full" />
                <Skeleton className="h-10 w-full" />
              </>
            ) : (
              orderedTree.map(({ category, depth }) => (
                <CategoryConsentRow
                  key={category.id}
                  tenureId={tenureId}
                  ensurePreference={ensurePreference}
                  category={category}
                  rule={ruleByCategoryId.get(category.id)}
                  categoriesById={categoriesById}
                  ruleByCategoryId={ruleByCategoryId}
                  guidanceByMode={guidanceByMode}
                  depth={depth}
                />
              ))
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Page root
// ---------------------------------------------------------------------------

function PrivacyPageInner() {
  const [selectedTenureId, setSelectedTenureId] = useState<number | null>(null);

  return (
    <div className="mt-4 space-y-4">
      <MyTenureSelect value={selectedTenureId} onChange={setSelectedTenureId} label="Character" />
      {selectedTenureId !== null && (
        <ConsentPanel key={selectedTenureId} tenureId={selectedTenureId} />
      )}
    </div>
  );
}

export function PrivacyPage() {
  return (
    <ErrorBoundary>
      <PrivacyPageInner />
    </ErrorBoundary>
  );
}
