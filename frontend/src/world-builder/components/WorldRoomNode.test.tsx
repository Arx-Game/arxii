import { screen } from '@testing-library/react';
import { ReactFlowProvider } from '@xyflow/react';

import { renderWithProviders } from '@/test/utils/renderWithProviders';
import type { WorldBuilderRoom } from '../types';
import { WorldRoomNode } from './WorldRoomNode';
import { makeWorldBuilderRoom } from '@/test/utils/worldBuilderFixtures';

const baseRoom: WorldBuilderRoom = makeWorldBuilderRoom({
  id: 1,
  is_social_hub: true,
  name: 'Golden Hart Taproom',
  fixture_key: 'arx-city/golden-hart-taproom',
});

function renderNode(room: WorldBuilderRoom) {
  return renderWithProviders(
    <ReactFlowProvider>
      <WorldRoomNode
        id="1"
        type="room"
        data={{ room, selected: false, onSelect: () => {} }}
        selected={false}
        selectable={false}
        deletable={false}
        draggable={false}
        dragging={false}
        zIndex={0}
        isConnectable={false}
        positionAbsoluteX={0}
        positionAbsoluteY={0}
      />
    </ReactFlowProvider>
  );
}

describe('WorldRoomNode', () => {
  it('shows no clue badge when the room has no clues', () => {
    renderNode(baseRoom);
    expect(screen.queryByTestId('world-room-clue-badge')).not.toBeInTheDocument();
  });

  it('shows a clue count badge when the room has clues', () => {
    renderNode({
      ...baseRoom,
      clues: [
        {
          id: 1,
          clue_name: 'Torn Letter',
          clue_slug: 'torn-letter',
          detect_difficulty_level: 3,
          fixture_key: null,
        },
      ],
      clue_triggers: [{ id: 2, clue_name: 'Whisper', clue_slug: 'whisper', fixture_key: null }],
    });
    expect(screen.getByTestId('world-room-clue-badge')).toHaveTextContent('2 clues');
  });
});
