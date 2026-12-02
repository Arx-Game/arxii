import type { Page, TestInfo } from '@playwright/test';

/** Longest payload kept per frame; a room state can run to many kilobytes. */
const MAX_PAYLOAD = 2000;

export interface SocketLog {
  /** Attach every recorded line to the test's output as `websocket-frames.txt`. */
  attach: (testInfo: TestInfo) => Promise<void>;
}

/**
 * Record every websocket the page opens: each frame sent and received, and each close
 * or error, with the time (#5313). The Playwright trace does not keep websocket frames,
 * so when entering the world fails, this file shows which message never arrived and
 * whether the socket really closed.
 */
export function recordWebSockets(page: Page): SocketLog {
  const lines: string[] = [];
  const stamp = () => new Date().toISOString();
  const clip = (payload: string | Buffer) => {
    const text = typeof payload === 'string' ? payload : `<${payload.length} bytes>`;
    return text.length > MAX_PAYLOAD ? `${text.slice(0, MAX_PAYLOAD)}...` : text;
  };
  page.on('websocket', (socket) => {
    const url = socket.url();
    lines.push(`${stamp()} open ${url}`);
    socket.on('framesent', (frame) => lines.push(`${stamp()} sent ${clip(frame.payload)}`));
    socket.on('framereceived', (frame) => lines.push(`${stamp()} received ${clip(frame.payload)}`));
    socket.on('socketerror', (error) => lines.push(`${stamp()} error ${error}`));
    socket.on('close', () => lines.push(`${stamp()} close ${url}`));
  });
  return {
    attach: async (testInfo) => {
      await testInfo.attach('websocket-frames.txt', {
        body: lines.join('\n'),
        contentType: 'text/plain',
      });
    },
  };
}
