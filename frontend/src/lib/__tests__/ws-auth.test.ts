import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/api', () => ({
    getFreshAccessToken: vi.fn(async () => 'tok'),
    wsBaseUrl: () => 'wss://h/api',
}));

class FakeSocket {
    static last: FakeSocket;
    sent: string[] = [];
    closed = false;
    binaryType = 'blob';
    onopen: (() => void) | null = null;
    private listeners: (() => void)[] = [];
    constructor(public url: string) { FakeSocket.last = this; }
    addEventListener(_: 'open', fn: () => void) { this.listeners.push(fn); }
    send(d: string) { this.sent.push(d); }
    close() { this.closed = true; }
    fireOpen() { this.listeners.forEach(f => f()); this.onopen?.(); }
}

describe('openAuthedSocket', () => {
    beforeEach(() => { vi.stubGlobal('window', { WebSocket: FakeSocket }); });
    afterEach(() => { vi.unstubAllGlobals(); });

    it('builds the URL without the token', async () => {
        const { wsUrl } = await import('@/lib/ws-reconnect');
        expect(wsUrl('yjs/note/1', { tab: 'a b' })).toBe('wss://h/api/ws/yjs/note/1?tab=a+b');
    });

    it('sends the auth frame before the caller\'s onopen', async () => {
        const { openAuthedSocket } = await import('@/lib/ws-reconnect');
        const ws = (await openAuthedSocket('wss://x', { isCancelled: () => false, binaryType: 'arraybuffer' }))!;
        ws.onopen = () => ws.send('hello');
        (ws as unknown as FakeSocket).fireOpen();
        expect((ws as unknown as FakeSocket).sent).toEqual([JSON.stringify({ type: 'auth', token: 'tok' }), 'hello']);
        expect(ws.binaryType).toBe('arraybuffer');
    });

    it('returns null when cancelled, closes when cancelled before open', async () => {
        const { openAuthedSocket } = await import('@/lib/ws-reconnect');
        expect(await openAuthedSocket('wss://x', { isCancelled: () => true })).toBeNull();
        let gone = false;
        const ws = (await openAuthedSocket('wss://x', { isCancelled: () => gone }))! as unknown as FakeSocket;
        gone = true;
        ws.fireOpen();
        expect(ws.closed).toBe(true);
        expect(ws.sent).toEqual([]);
    });
});
