import type { AccountData } from '@/evennia_replacements/types';
import { makeAccount } from '@/test/utils/accountFixtures';

export const mockAccount: AccountData = makeAccount();

export const mockStaffAccount: AccountData = makeAccount({
  id: 2,
  username: 'staffuser',
  display_name: 'Staff User',
  email: 'staff@test.com',
  character_slots: { total: null, used: 0, activity_total: 1, activity_used: 0, holders: [] },
  is_staff: true,
});
