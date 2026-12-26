import { ReactFlowProvider, type NodeProps } from '@xyflow/react';
import { screen } from '@testing-library/react';
import { vi } from 'vitest';

import { renderWithProviders } from '@/test/utils/renderWithProviders';
import type { ManagerRoom } from '../types';
import { RoomNode, type RoomNodeType } from './RoomNode';
import { TenantSection } from './TenantSection';

type Kind = ManagerRoom['tenancies'][number]['kind'];

function room(kinds: Kind[], mayAppoint = true): ManagerRoom {
  return {
    id: 7,
    name: 'The Blue Parlour',
    may_appoint_trustee: mayAppoint,
    tenancies: kinds.map((kind, index) => ({
      id: index + 1,
      tenant_persona_id: index + 10,
      tenant_name: `Holder ${index}`,
      kind,
      is_primary_home: false,
      ends_at: null,
    })),
  } as unknown as ManagerRoom;
}

function renderNode(value: ManagerRoom) {
  const props = {
    data: { room: value, selected: false, onSelect: vi.fn() },
  } as unknown as NodeProps<RoomNodeType>;
  renderWithProviders(
    <ReactFlowProvider>
      <RoomNode {...props} />
    </ReactFlowProvider>
  );
}

describe('who holds a room', () => {
  it('Regression for a trustee or a key counted as a tenant on the building map', () => {
    renderNode(room(['trustee', 'tenant', 'guest']));
    expect(screen.getByText('1 tenant')).toBeInTheDocument();
  });

  it('shows no tenant count for a room with only a trustee', () => {
    renderNode(room(['trustee']));
    expect(screen.queryByText(/tenant/)).not.toBeInTheDocument();
  });

  it('Regression for "Appoint a trustee" offered to somebody who may not', () => {
    renderWithProviders(<TenantSection room={room([], false)} runAction={vi.fn()} />);
    expect(screen.getByRole('radio', { name: 'Tenant' })).toBeInTheDocument();
    expect(screen.queryByRole('radio', { name: 'Trustee' })).not.toBeInTheDocument();
  });

  it('offers it to the owner', () => {
    renderWithProviders(<TenantSection room={room([])} runAction={vi.fn()} />);
    expect(screen.getByRole('radio', { name: 'Trustee' })).toBeInTheDocument();
  });
});
