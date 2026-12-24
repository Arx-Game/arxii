import { render, screen, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi } from 'vitest';
import { ThreadCard } from '../ThreadCard';
import type { Thread } from '../../../types';
import { makeThread, makeThreadHubSummary } from '@/test/utils/threadFixtures';

const cappedThread = (overrides: Partial<Thread> = {}): Thread =>
  makeThread({
    display_name: overrides.name ?? 'Test Thread',
    level: 30,
    developed_points: 50,
    level_cap: 10,
    effective_cap: 10,
    ...overrides,
  });

describe('ThreadCard', () => {
  it('renders thread name', () => {
    render(
      <ThreadCard thread={cappedThread()} summary={makeThreadHubSummary()} onClick={vi.fn()} />
    );
    expect(screen.getByText('Test Thread')).toBeInTheDocument();
  });

  it('names an unnamed Gift thread by its Gift, the server display name', () => {
    render(
      <ThreadCard
        thread={cappedThread({ name: '', display_name: 'Kindling' })}
        summary={makeThreadHubSummary()}
        onClick={vi.fn()}
      />
    );
    expect(screen.getByText('Kindling')).toBeInTheDocument();
    expect(screen.queryByText('(unnamed)')).not.toBeInTheDocument();
  });

  it('renders target_kind badge', () => {
    render(
      <ThreadCard
        thread={cappedThread({ target_kind: 'TECHNIQUE' })}
        summary={makeThreadHubSummary()}
        onClick={vi.fn()}
      />
    );
    expect(screen.getByText('TECHNIQUE')).toBeInTheDocument();
  });

  it('renders the stored level', () => {
    render(
      <ThreadCard
        thread={cappedThread({ level: 30 })}
        summary={makeThreadHubSummary()}
        onClick={vi.fn()}
      />
    );
    expect(screen.getByText('Level 30')).toBeInTheDocument();
  });

  it('renders resonance name', () => {
    render(
      <ThreadCard
        thread={cappedThread({ resonance_name: 'Praedari' })}
        summary={makeThreadHubSummary()}
        onClick={vi.fn()}
      />
    );
    expect(screen.getByText('Praedari')).toBeInTheDocument();
  });

  it('shows "normal" state when thread is not in any summary list', () => {
    render(
      <ThreadCard
        thread={cappedThread({ id: 99 })}
        summary={makeThreadHubSummary()}
        onClick={vi.fn()}
      />
    );
    expect(screen.getByTestId('thread-state-badge-normal')).toBeInTheDocument();
  });

  it('shows "ready" state when thread is in ready_thread_ids', () => {
    render(
      <ThreadCard
        thread={cappedThread({ id: 5 })}
        summary={makeThreadHubSummary({ ready_thread_ids: [5] })}
        onClick={vi.fn()}
      />
    );
    expect(screen.getByTestId('thread-state-badge-ready')).toBeInTheDocument();
  });

  it('shows "near_xp_lock" state when thread is in near_xp_lock_thread_ids', () => {
    render(
      <ThreadCard
        thread={cappedThread({ id: 5 })}
        summary={makeThreadHubSummary({
          near_xp_lock_thread_ids: [
            { thread_id: 5, boundary_level: 30, xp_cost: 10, dev_points_to_boundary: 5 },
          ],
        })}
        onClick={vi.fn()}
      />
    );
    expect(screen.getByTestId('thread-state-badge-near_xp_lock')).toBeInTheDocument();
  });

  it('shows "blocked" state when thread is in blocked_thread_ids', () => {
    render(
      <ThreadCard
        thread={cappedThread({ id: 5 })}
        summary={makeThreadHubSummary({ blocked_thread_ids: [5] })}
        onClick={vi.fn()}
      />
    );
    expect(screen.getByTestId('thread-state-badge-blocked')).toBeInTheDocument();
  });

  it('blocked takes priority over near_xp_lock and ready', () => {
    render(
      <ThreadCard
        thread={cappedThread({ id: 5 })}
        summary={makeThreadHubSummary({
          blocked_thread_ids: [5],
          ready_thread_ids: [5],
          near_xp_lock_thread_ids: [
            { thread_id: 5, boundary_level: 30, xp_cost: 10, dev_points_to_boundary: 5 },
          ],
        })}
        onClick={vi.fn()}
      />
    );
    expect(screen.getByTestId('thread-state-badge-blocked')).toBeInTheDocument();
  });

  it('calls onClick with the thread when clicked', () => {
    const handleClick = vi.fn();
    const thread = cappedThread({ id: 7 });
    render(<ThreadCard thread={thread} summary={makeThreadHubSummary()} onClick={handleClick} />);
    fireEvent.click(screen.getByTestId('thread-card-7'));
    expect(handleClick).toHaveBeenCalledOnce();
    expect(handleClick).toHaveBeenCalledWith(thread);
  });
  it('says the thread mix in words when it holds several resonances', () => {
    render(
      <ThreadCard
        thread={cappedThread({
          id: 3,
          resonances: [
            { resonance_id: 1, resonance_name: 'Fury', amount: 30, leads: true },
            { resonance_id: 2, resonance_name: 'Domination', amount: 10, leads: false },
          ],
        })}
        summary={makeThreadHubSummary()}
        onClick={vi.fn()}
      />
    );
    expect(screen.getByTestId('thread-card-mix-3')).toHaveTextContent(
      'mostly Fury, some Domination'
    );
  });

  it('names the leading resonance when the thread has no rows', () => {
    render(
      <ThreadCard
        thread={cappedThread({ id: 4 })}
        summary={makeThreadHubSummary()}
        onClick={vi.fn()}
      />
    );
    expect(screen.getByTestId('thread-card-mix-4')).toHaveTextContent('Bene');
  });
});
