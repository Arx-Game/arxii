import { expect, test, type Page } from '@playwright/test';

import {
  createMockDraft,
  mockCGGiftOptions,
  mockCGTechniqueOptions,
  mockPath,
  mockResonances,
  mockSelfTaughtTradition,
  mockTradition,
} from '../../src/character-creation/__tests__/fixtures';
import { BEGINNING, CRADLE, DRAFT_ID, mockCg, TAROT } from './fixtures/cgLineage';

/**
 * Review evidence for #5705: the creation pages after the wording pass, with Paths, Traditions,
 * gifts, a fighting style and an enemy to choose. The production build, with prepared data and
 * none of the staff texts, so each line shown is the one in the code.
 */

type Draft = ReturnType<typeof createMockDraft>;

const API = '/api/character-creation';

const SUGGESTIONS = [
  {
    id: 1,
    path_id: 1,
    path_name: mockPath.name,
    skill_id: 41,
    skill_name: 'Riding',
    skill_category: 'physical',
    suggested_value: 20,
    display_order: 1,
  },
];

const PATHS = [
  { ...mockPath, icon_name: 'swords', skill_suggestions: SUGGESTIONS },
  { ...mockPath, id: 2, name: 'The Voice', aspects: ['Court', 'Song'], icon_name: 'crown' },
];

const TRADITIONS = [
  {
    ...mockTradition,
    codex_entry_ids: [],
    state_line: 'Living masters',
    taught_skill_names: ['Reflection', 'Villainy', 'Mercy'],
  },
  { ...mockSelfTaughtTradition, state_line: 'Self-taught' },
];

const STYLE = {
  id: 1,
  name: 'Quick Blades',
  description: '',
  defense_style: 'evasion',
  defense_style_display: 'Evasion',
  armor_share_tenths: 3,
  hit_stat_name: 'agility',
  weapon_kinds: [{ value: 'one_handed', label: 'One-handed melee' }],
  armor_kinds: [{ value: 'light', label: 'Light armor' }],
};

/** A style with no weapon kind and no hit stat fights with magic (#5961). */
const MAGIC_STYLE = {
  ...STYLE,
  id: 2,
  name: 'PLACEHOLDER fights with magic, barrier',
  defense_style: 'barrier',
  defense_style_display: 'Barrier',
  armor_share_tenths: 4,
  hit_stat_name: null,
  weapon_kinds: [],
  armor_kinds: [
    { value: 'light_armor', label: 'Light Armor' },
    { value: 'robe', label: 'Robe' },
  ],
};

const EVERY_STAGE_DONE = Object.fromEntries(
  Array.from({ length: 11 }, (_, index) => [index + 1, true])
) as Draft['stage_completion'];

function draftAt(stage: number, overrides: Partial<Draft> = {}): Draft {
  return createMockDraft({
    id: DRAFT_ID,
    current_stage: stage as Draft['current_stage'],
    selected_area: {
      id: 1,
      name: 'Arx City',
      description: '',
      crest_image: null,
      realm_theme: 'arx',
      realm_slug: 'arx',
      realm_name: 'Arx',
    } as unknown as Draft['selected_area'],
    selected_beginnings: BEGINNING as unknown as Draft['selected_beginnings'],
    selected_species: { id: 1, name: 'Human', description: '' } as Draft['selected_species'],
    selected_gender: { id: 2, key: 'female', display_name: 'Female' },
    selected_origin_template: CRADLE as unknown as Draft['selected_origin_template'],
    family_path: 'none',
    age: 25,
    stage_completion: EVERY_STAGE_DONE,
    visited_stages: [1, 2, 3, 5, 6, 7, 8, 9, 10, 11] as Draft['visited_stages'],
    ...overrides,
  });
}

/** Opens creation on the draft's stage. `answers` win over the shared creation fixture. */
async function openStage(page: Page, draft: Draft, answers: Record<string, unknown> = {}) {
  await page.setViewportSize({ width: 1280, height: 1000 });
  await mockCg(page, CRADLE);
  const table: Record<string, unknown> = {
    [`${API}/drafts/`]: [draft],
    [`${API}/drafts/${DRAFT_ID}/`]: draft,
    [`${API}/explanations/`]: {},
    [`${API}/paths/`]: PATHS,
    [`${API}/traditions/`]: TRADITIONS,
    [`${API}/gifts/`]: mockCGGiftOptions.map((gift) => ({ ...gift, codex_entry_id: null })),
    [`${API}/technique-options/`]: mockCGTechniqueOptions.map((technique) => ({
      ...technique,
      codex_entry_id: null,
    })),
    [`${API}/combat-styles/`]: [STYLE, MAGIC_STYLE],
    [`${API}/drafts/${DRAFT_ID}/offers/`]: { offers: [], terms: [], glimpse_cards: [] },
    '/api/magic/resonances/': mockResonances,
    '/api/skills/path-skill-suggestions/': SUGGESTIONS,
    ...answers,
  };
  await page.route('**/api/**', (route) => {
    const { pathname } = new URL(route.request().url());
    return pathname in table ? route.fulfill({ json: table[pathname] }) : route.fallback();
  });
  await page.goto('/characters/create');
}

test.afterEach(async ({ page }) => {
  await expect(page.getByText('Something went wrong')).toHaveCount(0);
  await expect(page.locator('body')).not.toContainText('·');
});

test('the Path cards', async ({ page }, testInfo) => {
  await openStage(page, draftAt(5, { selected_path: PATHS[0] }));
  await expect(page.getByText('The Voice', { exact: true })).toBeVisible();
  await expect(page.getByText('Court Song')).toBeVisible();
  await expect(page.getByText('Suggested skills: Riding')).toBeVisible();
  await expect(page.locator('#note-path')).toContainText(
    /Suggested skills\W+can be changed on Attributes/
  );
  await expect(page.getByText(/you freely allocate/)).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath('path.png'), fullPage: true });
});

test('the Tradition and Gift cards', async ({ page }, testInfo) => {
  await openStage(page, draftAt(6, { selected_path: PATHS[0], selected_tradition: TRADITIONS[0] }));
  // The chosen Tradition's step is closed; open it, then its card.
  await page.getByText('Tradition', { exact: true }).first().click();
  await expect(page.getByText('Teaches Reflection, Villainy, and Mercy')).toBeVisible();
  await expect(page.getByText('Self-taught Awards 75')).toBeVisible();
  await expect(page.getByText('Flame Ascendant', { exact: true })).toBeVisible();
  await expect(page.getByText('Teaches well', { exact: true }).last()).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('tradition-and-gift.png'), fullPage: true });
});

test('the technique, resonance and style steps', async ({ page }, testInfo) => {
  const feeling = mockResonances.find((row) => row.affinity_name === 'Primal')!;
  await openStage(
    page,
    draftAt(6, {
      selected_path: PATHS[0],
      selected_tradition: TRADITIONS[0],
      draft_data: {
        selected_gift_id: 2,
        selected_technique_ids: [10],
        gift_resonance_weights: [
          { resonance_id: feeling.id, weight: 10 },
        ] as unknown as Draft['draft_data']['gift_resonance_weights'],
      },
    })
  );
  await expect(page.getByText('Shadow Strike').first()).toBeVisible();
  await expect(page.getByText('one-handed melee (hits with Agility)')).toBeVisible();
  await expect(page.getByText('evasion (light armor, 3 of 10 counts)')).toBeVisible();
  // The magic style names no weapon and no stat.
  await expect(page.getByText('magic', { exact: true })).toBeVisible();
  await expect(page.getByText('barrier (light armor or robe, 4 of 10 counts)')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('style.png'), fullPage: true });
});

test('the empty Path, Tradition and Gift lines', async ({ page }, testInfo) => {
  await openStage(
    page,
    draftAt(6, { selected_path: PATHS[0], selected_tradition: TRADITIONS[0] }),
    {
      [`${API}/gifts/`]: [],
    }
  );
  await expect(page.getByText('No gifts for this tradition and Path.')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('no-gifts.png'), fullPage: true });

  await page.unrouteAll({ behavior: 'wait' });
  await openStage(page, draftAt(6, { selected_path: PATHS[0] }), { [`${API}/traditions/`]: [] });
  await expect(page.getByText('No traditions for this Beginning.')).toBeVisible();
});

test('Attributes and Skills', async ({ page }, testInfo) => {
  const skill = (id: number, name: string, category = 'physical') => ({
    id,
    name,
    category,
    category_display: category,
    description: '',
    tooltip: '',
    display_order: id,
    is_active: true,
    specializations: [],
  });
  await openStage(
    page,
    draftAt(7, { selected_path: PATHS[0], draft_data: { skills: { 41: 30 } } as never }),
    {
      '/api/skills/skills/with_specializations/': [
        skill(41, 'Riding'),
        skill(42, 'Climbing'),
        skill(43, 'Manifestation', 'magic'),
      ],
      '/api/skills/skill-budget/': {
        id: 1,
        path_points: 50,
        free_points: 60,
        total_points: 110,
        points_per_tier: 10,
        specialization_unlock_threshold: 30,
        max_skill_value: 30,
        max_specialization_value: 30,
      },
    }
  );
  await expect(page.getByText('Specializations open at 30 in a skill')).toBeVisible();
  await expect(page.getByTitle('Already at 30').first()).toBeAttached();
  await expect(
    page.getByText(
      'Magic skills start untrained. Use and weekly training raise them. A mentor or an Academy course makes that faster.'
    )
  ).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('attributes.png'), fullPage: true });
});

test('Final Touches with an enemy to choose', async ({ page }, testInfo) => {
  await openStage(
    page,
    draftAt(10, {
      final_touches_prompts: ['enemy', 'officially_dead', 'alter_ego'] as never,
      final_touches_cards: [
        { distinction_id: 90, name: 'Old Grudge', prompt: 'enemy', detail: '', choices: [] },
      ],
      enemy_offers: [
        {
          kind: 'group',
          organization_id: 7,
          name: 'House Rouault',
          reach: 'house',
          power_tier: '',
          why: '',
          source: 'lineage',
          reason_id: null,
        },
        {
          kind: 'group',
          organization_id: 8,
          name: 'The Republic of Luxen',
          reach: 'realm',
          power_tier: '',
          why: '',
          source: 'beginning',
          reason_id: null,
        },
      ],
    })
  );
  await expect(page.getByText(/from Lineage/)).toBeVisible();
  await expect(page.getByText(/from Beginning/)).toBeVisible();
  await expect(page.getByText('Priced at review', { exact: true })).toBeVisible();
  await expect(
    page.getByPlaceholder('Optional. Shown as Background on the character sheet.')
  ).toBeVisible();
  await page.getByRole('button', { name: 'Select House Rouault' }).click();
  await expect(page.getByText(/Awards 32 CG points, bundles Marked/)).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('final-touches.png'), fullPage: true });
});

test('Lineage, Appearance and Identity', async ({ page }, testInfo) => {
  await openStage(page, draftAt(3), { [`${API}/tarot-cards/`]: TAROT });
  await expect(
    page.getByText('No card drawn. The card sets the surname.', { exact: true })
  ).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('lineage.png'), fullPage: true });

  await page.unrouteAll({ behavior: 'wait' });
  await openStage(page, draftAt(8));
  await expect(page.getByText('Clothing hides a marking on the parts it covers.')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('appearance.png'), fullPage: true });

  await page.unrouteAll({ behavior: 'wait' });
  await openStage(page, draftAt(9));
  await expect(page.getByText(/creates a Secret that others can uncover\./)).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('identity.png'), fullPage: true });
});
