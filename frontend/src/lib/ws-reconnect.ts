/**
 * Connection + reconnect policy shared by the WebSocket clients (use-collaboration,
 * yjs-room).
 *
 * - Backoff 2s → 30s, retried indefinitely: an outage longer than a few
 *   minutes (server restart, laptop asleep) must not leave the page
 *   permanently offline.
 * - The backoff resets on the first *message*, not on open: the server
 *   accepts the socket before it checks the auth frame, so "opened" says
 *   nothing about whether it will stay.
 * - 1008 (policy violation) is how the server refuses auth or access. One
 *   retry is allowed, since each connect fetches a fresh token first
 *   (getFreshAccessToken), so an expired token is covered. A second 1008 in
 *   a row is a real refusal and stops the loop instead of hammering it.
 * - Coming back online or to a visible tab reconnects straight away
 *   rather than waiting out the backoff.
 */
import { getFreshAccessToken, wsBaseUrl } from '@/lib/api';

const MIN_DELAY_MS = 2_000;
const MAX_DELAY_MS = 30_000;
const POLICY_VIOLATION = 1008;

export interface ReconnectPolicy {
    /** Call from onmessage: the server accepted us. */
    onMessage(): void;
    /** Call from onclose (unless the component is cleaning up). */
    onClose(code: number): void;
    /** Stop timers and listeners (component cleanup). */
    dispose(): void;
}

export function createReconnectPolicy(connect: () => void): ReconnectPolicy {
    let attempt = 0;
    let policyCloses = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;

    const reconnectNow = () => {
        if (stopped || timer === undefined) return; // connected, or gave up
        clearTimeout(timer);
        timer = undefined;
        connect();
    };
    const onVisible = () => {
        if (document.visibilityState === 'visible') reconnectNow();
    };
    window.addEventListener('online', reconnectNow);
    document.addEventListener('visibilitychange', onVisible);

    return {
        onMessage() {
            attempt = 0;
            policyCloses = 0;
        },
        onClose(code: number) {
            if (stopped) return;
            if (code === POLICY_VIOLATION && ++policyCloses >= 2) {
                stopped = true;
                return;
            }
            const delay = Math.max(MIN_DELAY_MS, Math.min(1000 * 2 ** attempt, MAX_DELAY_MS));
            attempt++;
            clearTimeout(timer);
            timer = setTimeout(() => {
                timer = undefined;
                connect();
            }, delay);
        },
        dispose() {
            stopped = true;
            clearTimeout(timer);
            timer = undefined;
            window.removeEventListener('online', reconnectNow);
            document.removeEventListener('visibilitychange', onVisible);
        },
    };
}

/**
 * `wss://…/api/ws/<path>` for a WebSocket route (empty during SSR).
 * The token is never in the URL (CWE-598: it would leak to history, nginx
 * logs and Referer); openAuthedSocket sends it as the first frame.
 */
export function wsUrl(path: string, query?: Record<string, string>): string {
    const base = wsBaseUrl();
    if (!base) return '';
    const qs = query ? `?${new URLSearchParams(query)}` : '';
    return `${base}/ws/${path}${qs}`;
}

/**
 * Open a socket that authenticates with its first frame, as every backend
 * WebSocket route requires (routers/websocket.py::_auth_via_first_frame
 * closes with 1008 after a few seconds without it). The token is fetched
 * fresh per connect, so a reconnect after it lapsed doesn't replay the
 * mount-time one. Returns null when the caller went away meanwhile or there
 * is no session. The auth frame is sent by an `open` listener registered
 * before the caller's `onopen`, so it always goes first; if the caller is
 * gone by then the socket is closed instead.
 */
export async function openAuthedSocket(
    url: string,
    { isCancelled, binaryType }: { isCancelled: () => boolean; binaryType?: BinaryType },
): Promise<WebSocket | null> {
    const token = await getFreshAccessToken();
    if (isCancelled() || !token || !url) return null;
    const ws = new window.WebSocket(url);
    if (binaryType) ws.binaryType = binaryType;
    ws.addEventListener('open', () => {
        if (isCancelled()) { ws.close(); return; }
        ws.send(JSON.stringify({ type: 'auth', token }));
    });
    return ws;
}
